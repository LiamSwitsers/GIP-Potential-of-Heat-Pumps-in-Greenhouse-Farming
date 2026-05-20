import pandas as pd
import requests
from io import StringIO
from datetime import timedelta, datetime
from urllib.parse import quote_plus
from elia_opendata import EliaDataProcessor
from elia_opendata.dataset_catalog import IMBALANCE_PRICES_QH_POST_MARI
from entsoe import EntsoePandasClient
import pvlib

def get_combined_energy_data(
    start_date,
    end_date,
    entsoe_api_key,
    lat=50.85,
    lon=4.35,
    peak_power=5.0,
    tilt=35,
    azimuth=180
):

    # --- 1. ELIA DATA (Inbalans) ---
    processor = EliaDataProcessor(return_type="pandas")
    print(f"Ophalen Elia data voor {start_date.year}...")

    df_elia_raw = processor.fetch_data_between(
        start_date,
        end_date,
        dataset_id=IMBALANCE_PRICES_QH_POST_MARI
    )

    if df_elia_raw is None or df_elia_raw.empty:
        return pd.DataFrame()

    df_elia = df_elia_raw[['datetime', 'imbalanceprice', 'systemimbalance']].copy()
    df_elia['datetime'] = pd.to_datetime(df_elia['datetime'], utc=True).dt.tz_localize(None)
    df_elia_h = df_elia.set_index('datetime').resample('h').mean(numeric_only=True)

    # --- 2. KMI DATA (Temperatuur) ---
    print("Ophalen KMI data (T_KMI)...")

    start_str = start_date.strftime('%Y-%m-%dT%H:%M:%SZ')
    end_str = (end_date + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ')

    cql = f"code = 6447 AND timestamp DURING {start_str}/{end_str}"

    url_kmi = (
        "https://opendata.meteo.be/service/ows?"
        "service=wfs&version=2.0.0&request=getFeature"
        "&typeNames=synop:synop_data"
        "&outputformat=csv"
        f"&CQL_FILTER={quote_plus(cql)}"
    )

    try:
        res_kmi = requests.get(url_kmi, timeout=30)

        df_kmi_raw = pd.read_csv(StringIO(res_kmi.text))
        df_kmi_raw['datetime'] = pd.to_datetime(df_kmi_raw['timestamp']).dt.tz_localize(None)

        df_kmi_h = df_kmi_raw.set_index('datetime')[['temp']].apply(pd.to_numeric, errors='coerce').resample('h').mean()
        df_kmi_h.rename(columns={'temp': 'Temperatuur_KMI_C'}, inplace=True)

    except:
        df_kmi_h = pd.DataFrame(columns=['Temperatuur_KMI_C'], index=df_elia_h.index)

    # --- 3. ENTSO-E DATA (Prices AND Generation) ---
    print("Ophalen ENTSO-E data (Prijzen + Generatie Mix)...")
    try:
        client = EntsoePandasClient(api_key=entsoe_api_key)
        start_tz = pd.Timestamp(start_date).tz_localize('Europe/Brussels')
        end_tz = pd.Timestamp(end_date).tz_localize('Europe/Brussels')

        # Prices
        prices = client.query_day_ahead_prices('BE', start=start_tz, end=end_tz)
        df_entsoe = pd.DataFrame(prices, columns=['day_ahead_price']).resample('h').mean()
        
        # Generation Mix
        gen = client.query_generation('BE', start=start_tz, end=end_tz).resample('h').mean().fillna(0)
        
        # FIX: Check if MultiIndex and simplify
        if isinstance(gen.columns, pd.MultiIndex):
            # We only want the 'Actual Aggregated' generation, not consumption/back-feed
            gen = gen.xs('Actual Aggregated', level=1, axis=1, drop_level=True)
        
        # Add Generation to the ENTSO-E dataframe with prefix
        for col in gen.columns:
            column_name = f"Grid_MW_{str(col).replace(' ', '_')}"
            # Ensure we only take one column even if duplicates exist
            data_to_add = gen[col]
            if isinstance(data_to_add, pd.DataFrame):
                data_to_add = data_to_add.iloc[:, 0] # Take the first instance
                
            df_entsoe[column_name] = data_to_add

        df_entsoe.index = df_entsoe.index.tz_convert('Europe/Brussels').tz_localize(None)
    except Exception as e:
        print(f"ENTSO-E Error: {e}")
        df_entsoe = pd.DataFrame(index=df_elia_h.index)

# --- 4. OPEN-METEO & PVLIB (Vervangt PVGIS) ---
    print("Ophalen Open-Meteo data & berekenen PV output via PVLib...")
    try:
        om_url = "https://archive-api.open-meteo.com/v1/archive"
        om_params = {
            "latitude": lat, "longitude": lon,
            "start_date": start_date.strftime('%Y-%m-%d'),
            "end_date": end_date.strftime('%Y-%m-%d'),
            "hourly": ["shortwave_radiation", "temperature_2m"],
            "timezone": "UTC"  # FORCEER UTC OM DST-PROBLEMEN TE VOORKOMEN
        }
        res_om = requests.get(om_url, params=om_params, timeout=30).json()
        df_om = pd.DataFrame(res_om['hourly'])
        
        # Gebruik UTC index voor de berekeningen, dat heeft geen wintertijd-sprongen
        df_om['time'] = pd.to_datetime(df_om['time'], utc=True)
        df_om.set_index('time', inplace=True)

        # PVLib Berekeningen op de UTC-index
        gamma, pr = -0.004, 0.85
        solpos = pvlib.solarposition.get_solarposition(df_om.index, lat, lon)
        zenith = solpos['zenith']
        ghi_clean = df_om['shortwave_radiation'].copy()
        ghi_clean.loc[zenith > 89] = 0
        
        dni_extra = pvlib.irradiance.get_extra_radiation(df_om.index)
        erbs_data = pvlib.irradiance.erbs(ghi_clean, zenith, df_om.index.dayofyear)
        
        poa = pvlib.irradiance.get_total_irradiance(
            surface_tilt=tilt, surface_azimuth=azimuth,
            solar_zenith=zenith, solar_azimuth=solpos['azimuth'],
            dni=erbs_data['dni'], ghi=ghi_clean, dhi=erbs_data['dhi'],
            dni_extra=dni_extra, model='haydavies'
        )
        
        poa_corrected = poa['poa_global'].clip(upper=dni_extra)
        t_cell_pvlib = pvlib.temperature.faiman(poa_corrected, df_om['temperature_2m'])
        
        df_om['PV_Vermogen_W'] = (poa_corrected / 1000) * peak_power*1000 * (1 + gamma * (t_cell_pvlib - 25)) * pr
        df_om['PV_Vermogen_W'] = df_om['PV_Vermogen_W'].fillna(0).clip(lower=0, upper=peak_power * 1.2 *1000)
        df_om['Solar_Radiation_Wm2'] = ghi_clean
        
        # Zet nu pas terug naar de lokale Brussels tijd voor de Excel
        df_om.index = df_om.index.tz_convert('Europe/Brussels').tz_localize(None)
        df_om = df_om[['PV_Vermogen_W', 'Solar_Radiation_Wm2']]

    except Exception as e:
        print(f"Open-Meteo/PVLib Error: {e}")
        # Als het fout gaat, print dan de exacte regel waar het misging
        import traceback
        traceback.print_exc() 
        df_om = pd.DataFrame(index=df_elia_h.index, columns=['PV_Vermogen_W', 'Solar_Radiation_Wm2']).fillna(0)

    except Exception as e:
        print(f"Open-Meteo/PVLib Error: {e}")
        df_om = pd.DataFrame(index=df_elia_h.index, columns=['PV_Vermogen_W', 'Solar_Radiation_Wm2']).fillna(0)

# --- 5. SAMENVOEGEN ---
    print("Samenvoegen tot finaal bestand...")
    
    # Zorg dat alle indices naive datetimes zijn
    df_elia_h.index = df_elia_h.index.tz_localize(None)
    df_kmi_h.index = df_kmi_h.index.tz_localize(None)
    df_entsoe.index = df_entsoe.index.tz_localize(None)
    df_om.index = df_om.index.tz_localize(None)

    final_data = df_elia_h.join([df_kmi_h, df_entsoe, df_om], how='left')
    final_data = final_data.ffill().bfill().fillna(0)

    # --- EXPORT ---
    filename = "Input_Data_2025_Compleet.xlsx"
    final_data.index.name = 'Tijdstip'
    final_data.reset_index().to_excel(filename, index=False)

    print("-" * 40)
    print(f"✅ SUCCES: {filename} gegenereerd")
    print("Data verkregen via Open-Meteo & PVLib.")
    print("-" * 40)

    return final_data


if __name__ == "__main__":
    ENTSOE_KEY = "e082e9a4-f66b-4285-a3da-c9d70c466240"
    START = datetime(2025, 1, 1)
    END = datetime(2025, 12, 31)

    get_combined_energy_data(START, END, ENTSOE_KEY)


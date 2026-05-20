import pandas as pd
from entsoe import EntsoePandasClient
from datetime import datetime

def generate_grid_data(
    api_key,
    start_date,
    end_date,
    composition_filename="stroomsamenstelling_belgie.csv",
    intensity_filename="co2_intensiteit_belgie.csv"
):
    print("Ophalen ENTSO-E data...")
    try:
        # 1. Client + tijdzone
        client = EntsoePandasClient(api_key=api_key)

        start_tz = pd.Timestamp(start_date).tz_localize("Europe/Brussels")
        end_tz = pd.Timestamp(end_date).tz_localize("Europe/Brussels")

        gen = (
            client.query_generation(
                "BE",
                start=start_tz,
                end=end_tz
            )
            .resample("h")
            .mean()
            .fillna(0)
        )
        # 3. MultiIndex vereenvoudigen
        if isinstance(gen.columns, pd.MultiIndex):
            gen = gen.xs(
                "Actual Aggregated",
                level=1,
                axis=1,
                drop_level=True
            )

        print("\nKolommen gevonden:")
        print(gen.columns.tolist())

        # 4. CO2-factoren
        FACTORS = {
            'Biomass': 0.071,
            'Energy storage': 0.000,
            'Fossil Gas': 0.205,
            'Fossil Oil': 3.13,
            'Hydro Pumped Storage': 0.00,
            'Hydro Run-of-river and poundage': 0.00,
            'Nuclear': 0.00,
            'Other': 0.00,
            'Solar': 0.00,
            'Waste': 1.351,
            'Wind Offshore': 0.00,
            'Wind Onshore': 0.00
        }

        valid_cols = [c for c in FACTORS if c in gen.columns]

        # 5. Samenstelling exporteren
        df_composition = pd.DataFrame(index=gen.index)

        for col in valid_cols:

            clean_name = (
                col.replace(" ", "_")
                   .replace("-", "_")
            )

            df_composition[f"Grid_MW_{clean_name}"] = gen[col]

        # Tijdzone verwijderen
        df_composition.index = (
            df_composition.index
            .tz_convert("Europe/Brussels")
            .tz_localize(None)
        )

        df_composition.index.name = "Tijdstip"

        # Opslaan
        df_composition.to_csv(
            composition_filename,
            sep=';',
            decimal=',',
            index=True
        )

        print(f"\n✅ Samenstelling opgeslagen:")
        print(composition_filename)

        # 6. CO2-intensiteit berekenen
        total_generation = gen[valid_cols].sum(axis=1)

        weighted_co2 = sum(
            gen[col] * FACTORS[col]
            for col in valid_cols
        )

        grid_intensity = (
            weighted_co2 / total_generation
        ).fillna(0)

        # 7. Intensiteit exporteren
        df_intensity = pd.DataFrame(index=gen.index)

        df_intensity["Grid_CO2_kg_per_kWh"] = grid_intensity

        # Tijdzone verwijderen
        df_intensity.index = (
            df_intensity.index
            .tz_convert("Europe/Brussels")
            .tz_localize(None)
        )

        df_intensity.index.name = "Tijdstip"

        # Opslaan
        df_intensity.to_csv(
            intensity_filename,
            sep=';',
            decimal=',',
            index=True
        )

        print(f"\n✅ CO2-intensiteit opgeslagen:")
        print(intensity_filename)

        # 8. Eerste waarde tonen
        first_value = df_intensity["Grid_CO2_kg_per_kWh"].iloc[0]

        print("\nEerste CO2-waarde:")
        print(f"{first_value:.6f} kg CO2/kWh")

        return df_composition, df_intensity

    except Exception as e:
        print(f"\n❌ Fout: {e}")
        return None, None


if __name__ == "__main__":

    ENTSOE_KEY = "e082e9a4-f66b-4285-a3da-c9d70c466240"

    START = datetime(2025, 1, 1)
    END = datetime(2025, 12, 31)

    generate_grid_data(
        ENTSOE_KEY,
        START,
        END
    )
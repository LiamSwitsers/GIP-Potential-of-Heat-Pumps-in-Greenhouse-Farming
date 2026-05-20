import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

# 1. Lees de data (CSV aangepast aan jouw simulatie-output)
file_path = "Base_case.csv"
df = pd.read_csv(file_path)

# Maak een echte Tijdstip kolom op basis van Maand, Dag en Uur
df['Tijdstip'] = pd.to_datetime({'year': 2025, 
                                 'month': df['Maand'], 
                                 'day': df['Dag'], 
                                 'hour': df['Uur']})


df = df.dropna(subset=['Q_wp', 'T_binnen'])

# 2. Tijd-labels en X-as voorbereiding
tijd_data = df['Tijdstip']
timestamps = [t.strftime('%m-%d %Hh') for t in tijd_data]
x = np.arange(len(df))

''' ------------------- SCHERM 1: TECHNISCHE DATA ------------------- '''
fig1, (ax_heat, ax_temp, ax_soc) = plt.subplots(3, 1, figsize=(14, 12), sharex=True)

# Warmte balans
ax_heat.stackplot(x, df['Q_wkk'], df['Q_wp'], df['Q_eb'], df['Q_solar'],
                  labels=['WKK', 'Warmtepomp', 'E-Boiler', 'Solar Gain'],
                  colors=['#2ca02c', '#1f77b4', '#ff7f0e', '#ffd700'], alpha=0.7)

ax_heat.plot(x, df['Q_unused'], color='red', linewidth=1.5, label='Ventilatie (Verlies)')
ax_heat.plot(x, df['Q_cooling'], color='blue', linewidth=1.5, label='Actieve koeling (WP)')
ax_heat.plot(x, df['Q_verdamping'], color='purple', linestyle='--', linewidth=1.5, label='Verdampingskoeling')
ax_heat.set_ylabel('Warmte [kW]')
ax_heat.set_title('Energetische Balans Serre')
ax_heat.legend(loc='upper left', ncol=2)

# Comfort grenzen (dynamisch op basis van uur)
t_min_lijn = [21 if (7 <= t.hour <= 21) else 18 for t in tijd_data]
t_max_lijn = [25 if (7 <= t.hour <= 21) else 21 for t in tijd_data]

ax_temp.plot(x, df['T_binnen'], color='darkred', lw=2, label='T_binnen (Gezien)')
ax_temp.plot(x, df['T_buiten'], color='gray', linestyle=':', label='T_buiten (KMI)')
ax_temp.fill_between(x, t_min_lijn, t_max_lijn, color='green', alpha=0.1, label='Comfort Range')
ax_temp.set_ylabel('Temperatuur [°C]')
ax_temp.legend(loc='upper left', ncol=2)

# Buffer status
ax_soc.fill_between(x, 0, df['SOC'], color='dodgerblue', alpha=0.3)
ax_soc.plot(x, df['SOC'], color='dodgerblue', lw=2, label='Buffer Inhoud')
ax_soc.set_ylabel('SOC [kWh]')
ax_soc.set_ylim(0, max(df['SOC']) * 1.1)
ax_soc.legend(loc='upper left')

plt.xticks(range(0, len(df), 24), [timestamps[i] for i in range(0, len(df), 24)], rotation=45)
fig1.tight_layout()

''' ------------------- SCHERM 2: FINANCIËLE DATA ------------------- '''
fig2, (ax_cost_split, ax_price_comp) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)

# Kostenverdeling
ax_cost_split.plot(x, df['Kosten_WP'], label='Kosten WP', alpha=0.8)
ax_cost_split.plot(x, df['Kosten_EB'], label='Kosten E-Boiler', alpha=0.8)
ax_cost_split.plot(x, df['Kosten_WKK_Netto'], label='Netto Kosten WKK (Gas - Elec)', alpha=0.8)
ax_cost_split.plot(x, df['Opbrengst_PV'], label='Opbrengst PV', linestyle='--')
ax_cost_split.plot(x, df['Totaal_per_uur'], color='black', lw=2, label='Totaal Netto Kosten/uur')
ax_cost_split.axhline(0, color='black', lw=0.8)
ax_cost_split.set_ylabel('Kosten [€/uur]')
ax_cost_split.set_title('Financieel Verloop')
ax_cost_split.legend(loc='upper left', ncol=2)

# Prijzen
ax_price_comp.plot(x, df['Stroomprijs'], color='orange', label='Elektriciteitsprijs [€/kWh]')
ax_price_comp.axhline(y=0.99/9.7, color='green', linestyle='--', label='Gasprijs referentie [€/kWh_th]')
ax_price_comp.set_ylabel('Marktprijzen [€/kWh]')
ax_price_comp.legend(loc='upper left')

plt.xticks(range(0, len(df), 24), [timestamps[i] for i in range(0, len(df), 24)], rotation=45)
fig2.tight_layout()

''' ------------------- SCHERM 3: CARBON EMISSIE ANALYSE ------------------- '''
fig3, (ax_co2, ax_cum) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)

# 1. Momentane uitstoot bronnen (kolomnamen aangepast aan simulatie code)
ax_co2.stackplot(x, df['Carbon_wkk'], df['Carbon_net'], 
                 labels=['CO2 uit Gas (WKK)', 'CO2 uit Net (Netto)'],
                 colors=['#7f7f7f', '#bcbd22'], alpha=0.7)
ax_co2.set_ylabel('CO2 Uitstoot [kg/uur]')
ax_co2.set_title('CO2-Emissies per uur (Gas vs Net)')
ax_co2.legend(loc='upper left')
ax_co2.grid(True, alpha=0.3)

# 2. Cumulatieve uitstoot
total_co2_hourly = df['Carbon_wkk'] + df['Carbon_net']
ax_cum.plot(x, total_co2_hourly.cumsum(), color='black', lw=2, label='Cumulatieve CO2 kg')
ax_cum.fill_between(x, 0, total_co2_hourly.cumsum(), color='gray', alpha=0.2)
ax_cum.set_ylabel('Totaal CO2 [kg]')
ax_cum.set_title('Totale Carbon Voetafdruk')
ax_cum.grid(True, alpha=0.3)

plt.xticks(range(0, len(df), 24), [timestamps[i] for i in range(0, len(df), 24)], rotation=45)
fig3.tight_layout()

plt.show()
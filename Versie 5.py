import pyomo.environ as aml
from pyomo.opt import SolverFactory
import pandas as pd
from heatpump_model import HeatPumpModel
from datetime import datetime
from greenhouse_energy_model_V1 import calculate_greenhouse_losses

'''----------------------------------- Parameters & Data -----------------------------------------'''

# --- STAP 1: LEES DE EXCEL DATA ---
bestandsnaam = "Input_Data_2025_Compleet.xlsx"
co2_bestandsnaam = "co2_intensiteit_belgie.csv"

try:
    # 1. Lees de hoofddata (Excel)
    data = pd.read_excel(bestandsnaam)
    data['Tijdstip'] = pd.to_datetime(data['Tijdstip'])
    data.set_index('Tijdstip', inplace=True)
    print(f"Succesvol data ingelezen uit {bestandsnaam}")
    
    # 2. Lees de CO2 data (CSV)
    # Let op: index_col=0 zorgt dat de tijd de index wordt
    co2_data = pd.read_csv(co2_bestandsnaam, sep=';', decimal=',', index_col=0)
    co2_data.index = pd.to_datetime(co2_data.index)
    
    # 3. Voeg de CO2-kolom toe aan de hoofd-dataframe
    # We gebruiken 'join' om de CO2-waarden op het juiste tijdstip bij de Excel-data te plakken
    # Zorg dat de kolomnaam in je CSV exact overeenkomt met wat je hieronder invult
    # Als de kolom in je CSV anders heet dan 'Grid_CO2_kg_per_kWh', hernoem hem dan hier:
    if 'Grid_CO2_kg_per_kWh' not in co2_data.columns:
        # Hernoem de eerste kolom van de CSV naar de naam die je model verwacht
        co2_data = co2_data.rename(columns={co2_data.columns[0]: 'Grid_CO2_kg_per_kWh'})
    
    # Voeg de kolom toe aan 'data'
    data = data.join(co2_data['Grid_CO2_kg_per_kWh'], how='left')
    
    # Check op missende waarden (als tijden niet perfect matchen)
    if data['Grid_CO2_kg_per_kWh'].isnull().any():
        print("Waarschuwing: Sommige tijdstippen in de Excel hebben geen CO2-waarde. Deze worden opgevuld.")
        data['Grid_CO2_kg_per_kWh'] = data['Grid_CO2_kg_per_kWh'].ffill().bfill()

except Exception as e:
    print(f"Fout bij het inlezen of koppelen van data: {e}")
    raise e

START = datetime(2025, 1, 1) #let op dat je deze mee aanpast indien je de excel data aanpast, is nodig voor carbon calculation
END = datetime(2025,  12, 31)
    
# Prijzen
gas_prijs = 0.5285         # €/m3
capaciteitstarief_prijs = 4.45   # euro/kW van hoogste maandelijkse piek

# Efficiënties & Capaciteiten
eb_eff = 0.996 
wkk_warmte_eff = 0.50
wkk_elec_eff_nom = 0.35  
max_cap_wkk = 1200
buffer_max = 6000          
buffer_verlies = 0.012     
min_vermogen_wkk = 0.3*max_cap_wkk
# --- CARBON PARAMETERS ---
max_carbon_emission = 35000000  # Stel hier je limiet in (bijv. 500.000 kg CO2)
A_value = 0.009 # 0.9 cent per kWh kosten voor in balans houden netbeheer
carbon_emission_wkk = 0.205 # CO2 per kWh
schaling_tov_vijf_kWH = 2

# --- NIEUWE BEREKENING VAN WARMTEVERLIES ---
# We roepen de functie aan om de UA-waarde (W/°C of W/K) te krijgen
greenhouse_data = calculate_greenhouse_losses(
    total_area_m2=10000, 
    width_m=100, 
    u_roof=5.8,   # Je kunt hier je variabelen invullen
    u_walls=5.8
)

# De UA-waarde is wat jij in je model gebruikt als 'warmteverlies' (W/K)
warmteverlies = greenhouse_data["UA Value (W/°C)"] / 1000



T_serre_min_dag = 21
T_serre_max_dag = 25
T_serre_min_nacht = 18
T_serre_max_nacht = 21
C_cap = 473.946          # Thermische massa serre (kWh/K) - schatting
T_start = 20         # Starttemperatuur serre bij aanvang simulatie
soc_start = 500      # Startinhoud buffer (kWh)
dag_start = 7
dag_eind = 21
max_ventilatie = 10000
i = 0.05 #interestvoet
n = 10 #afschrijftijd warmtepomp

# --- SOLAR HEATING PARAMETERS ---
A_glass = 10000      # A: oppervlakte glas [m²], dak wordt nu plat veronderdstelt
g_glass = 0.71       # g: solar heat gain coefficient [-]
# --- SCREEN PARAMETERS ---
g_screen = 0.45      # The screen blocks 50% of radiation when closed


# --- HEATPUMP MODEL ---
hp_cop = HeatPumpModel(
    hp_type="ASHP",
    model_type="carnot",
    mode = 'heating'
)

hp_eer = HeatPumpModel(
    hp_type="ASHP",
    model_type="carnot",
    mode = 'cooling'
)

T_sink_heating = 35
T_sink_cooling = 15  
schermen_nacht_reduction = 0.7

# --- STAP 2: MAAK DICTIONARIES VOOR PYOMO ---
temp_dict = {}
price_dict = {}
cop_dict = {}
eer_dict = {}
pv_dict = {}
solar_gain_dict = {}
co2_dict = {}
radiation_dict = {}

# --- STAP 2: MAAK DICTIONARIES VOOR PYOMO ---
# Ensure the index is actually a DatetimeIndex
data.index = pd.to_datetime(data.index)

for timestamp, row in data.iterrows():
    # timestamp is now guaranteed to be a pandas Timestamp object
    idx = (timestamp.month, timestamp.day, timestamp.hour)
    
    T_amb = row['Temperatuur_KMI_C']
    
    temp_dict[idx] = T_amb
    price_dict[idx] = row['day_ahead_price'] / 1000      
    pv_dict[idx] = row['PV_Vermogen_W'] / 1000 * schaling_tov_vijf_kWH
    
    # COP berekenen
    cop_dict[idx] = hp_cop.cop(T_amb, T_sink_heating)       
    
    # EER berekenen
    eer_dict[idx] = hp_eer.cop(T_amb, T_sink_cooling)

    # SOLAR GAIN BEREKENING: Q_rad = g * A * R
    # R = Solar_Radiation_Wm2 (W/m2), resultaat delen door 1000 voor kW
    # SOLAR GAIN BEREKENING WITH SCREEN LOGIC
    # schermen mogen ook snachts toe zijn want dan is de radiantie toch nul dit komt dus op hetzelfde neer als geen schermen
    solar_radiation_wm2 = row['Solar_Radiation_Wm2']
    solar_radiation_kwm2 = solar_radiation_wm2 / 1000
    radiation_dict[idx] = solar_radiation_kwm2
    
    # Kies juiste maximum binnentemperatuur
    if dag_start <= timestamp.hour <= dag_eind:
        Tmax = T_serre_max_dag
    else:
        Tmax = T_serre_max_nacht
    
    # Scherm sluiten als buiten warmer is dan gewenste binnentemperatuur
    if T_amb > Tmax - 2:        # kleine marge van 2 graden
        effective_g = g_glass * g_screen
    else:
        effective_g = g_glass
    
    solar_gain_dict[idx] = solar_radiation_kwm2 * A_glass * effective_g
    co2_dict[idx] = row['Grid_CO2_kg_per_kWh']
    
# --- STAP 3: DEFINIEER HET MODEL ---
model = aml.ConcreteModel()

model.TimePoints = aml.Set(initialize=sorted(temp_dict.keys()), dimen=3)

model.Temp = aml.Param(model.TimePoints, initialize=temp_dict)
model.Price = aml.Param(model.TimePoints, initialize=price_dict)
model.COP = aml.Param(model.TimePoints, initialize=cop_dict) 
model.EER = aml.Param(model.TimePoints, initialize=eer_dict) 
model.PV_Gen = aml.Param(model.TimePoints, initialize=pv_dict)
model.SolarGain = aml.Param(model.TimePoints, initialize=solar_gain_dict)
model.CO2_Intensity = aml.Param(model.TimePoints, initialize=co2_dict)
model.SolarRadiation = aml.Param(model.TimePoints, initialize=radiation_dict)
'''----------------------------------- Variabelen ------------------------------------------------'''
model.max_cap_wp = aml.Var(domain=aml.NonNegativeReals)   
model.max_cap_eb = aml.Var(domain=aml.NonNegativeReals) 
model.q_wp = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.q_eb = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.q_wkk = aml.Var(model.TimePoints, domain=aml.NonNegativeReals, bounds=(0, max_cap_wkk))
model.soc = aml.Var(model.TimePoints, domain=aml.NonNegativeReals, bounds=(0, buffer_max))
model.q_unused = aml.Var(model.TimePoints, domain=aml.NonNegativeReals) # Warmte die we wegventileren
model.q_verdampingskoeling = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)

model.wkk_aan = aml.Var(model.TimePoints, domain=aml.Binary)
model.wkk_start = aml.Var(model.TimePoints, domain=aml.Binary)

def binnen_temp_bounds_rule(model, m, d, h):
    if h >= dag_start and h <= dag_eind:
        return (T_serre_min_dag , T_serre_max_dag)
    else:
        return (T_serre_min_nacht , T_serre_max_nacht)

model.T_binnen = aml.Var(model.TimePoints, bounds=binnen_temp_bounds_rule)
model.ventilatie_mogelijk = aml.Var(model.TimePoints, domain=aml.Binary)
model.q_koeling = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.q_naar_buffer = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.q_uit_buffer = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.wp_modus = aml.Var(model.TimePoints, domain=aml.Binary) # 1 = Verwarmen, 0 = Koelen
model.grid_import = aml.Var(model.TimePoints, domain=aml.NonNegativeReals)
model.grid_export = aml.Var(model.TimePoints,domain=aml.NonNegativeReals)
model.grid_mode = aml.Var(model.TimePoints, domain=aml.Binary)



''''-------scenario's--------------'''
# toggle tussen technologieen aan en uit
#model.max_cap_eb.fix(0)
#model.max_cap_wp.fix(0)
#for t in model.TimePoints:
#    model.q_wkk[t].fix(0)
    
    
'''----------------------------------- Constraints ----------------------------------------------'''

ordered_time = sorted(temp_dict.keys())


# --- Constraint ventilatie enkel gratis mogelijk als het buiten kouder is ---

M_ventilatie_heat = max_ventilatie
M_ventilatie_temp = 60      # grootste temp verschil

def ventilatie_cap_rule(model, m, d, h):
    return model.q_unused[m, d, h] <= M_ventilatie_heat * model.ventilatie_mogelijk[m, d, h]

def ventilatie_alleen_als_warmer_binnen(model, m, d, h):
    return model.T_binnen[m, d, h] - model.Temp[m, d, h] >= -M_ventilatie_temp * (1 - model.ventilatie_mogelijk[m, d, h])

def ventilatie_verplicht_uit_als_buiten_warmer(model, m, d, h):
    return model.T_binnen[m, d, h] - model.Temp[m, d, h] <= M_ventilatie_temp * model.ventilatie_mogelijk[m, d, h]

model.vent_cap = aml.Constraint(model.TimePoints, rule=ventilatie_cap_rule)
model.vent_logic1 = aml.Constraint(model.TimePoints, rule=ventilatie_alleen_als_warmer_binnen)
model.vent_logic2 = aml.Constraint(model.TimePoints, rule=ventilatie_verplicht_uit_als_buiten_warmer)

# --- Max capaciteit wp en eb definieren (gaat niet met bounds in sectie variabelen) ---

# Voor de Warmtepomp
def wp_capaciteit_limiet_rule(model, m, d, h):
    # De som van verwarmingsvermogen en koelvermogen mag de max capaciteit niet overschrijden
    return model.q_wp[m, d, h] + model.q_koeling[m, d, h] <= model.max_cap_wp
model.wp_capaciteit_con = aml.Constraint(model.TimePoints, rule=wp_capaciteit_limiet_rule)

# Als wp_modus 1 is, mag q_wp tot max_cap gaan. Als wp_modus 0 is, moet q_wp 0 zijn.
def wp_verwarmen_alleen_bij_modus_1(model, m, d, h):
    return model.q_wp[m, d, h] <= model.max_cap_wp * model.wp_modus[m, d, h]

# Als wp_modus 0 is, mag q_koeling tot max_cap gaan. Als wp_modus 1 is, moet q_koeling 0 zijn.
def wp_koelen_alleen_bij_modus_0(model, m, d, h):
    return model.q_koeling[m, d, h] <= model.max_cap_wp * (1 - model.wp_modus[m, d, h])

model.wp_verwarm_con = aml.Constraint(model.TimePoints, rule=wp_verwarmen_alleen_bij_modus_1)
model.wp_koel_con = aml.Constraint(model.TimePoints, rule=wp_koelen_alleen_bij_modus_0)



# Voor de E-boiler
def eb_capaciteit_limiet_rule(model, m, d, h):
    return model.q_eb[m, d, h] <= model.max_cap_eb
model.eb_capaciteit_con = aml.Constraint(model.TimePoints, rule=eb_capaciteit_limiet_rule)


# voor verdampingskoeling 
def verdampings_capaciteit_limiet_rule(model, m, d, h):
    return model.q_verdampingskoeling[m, d, h] <= 10000*0.5*0.7        
model.verdamping_capaciteit_con = aml.Constraint(model.TimePoints, rule=verdampings_capaciteit_limiet_rule)


# --- Warmtebalans (Aangepast met SolarGain) ---


# --- 1. DE SERRE BALANS ---
def serre_balans_rule(model, m, d, h):
    current_idx = (m, d, h)
    pos = ordered_time.index(current_idx)
    prev_T_binnen = T_start if pos == 0 else model.T_binnen[ordered_time[pos-1]]

    # vraag_verlies = (model.T_binnen[m, d, h] - model.Temp[m, d, h]) * warmteverlies #stond er eerst
    # Dynamic heat loss: if h < dag_start (night), loss is reduced by 30%
    current_warmteverlies = warmteverlies
    if model.SolarRadiation[m,d,h] <= 10:       #TRESHOLD NOG TE BEPALEN!
        current_warmteverlies = warmteverlies * schermen_nacht_reduction # 30% energy saving from screen

    vraag_verlies = (model.T_binnen[m, d, h] - model.Temp[m, d, h]) * current_warmteverlies
    vraag_massa = C_cap * (model.T_binnen[m, d, h] - prev_T_binnen)

    # De zon komt hier binnen, maar kan NIET direct de buffer in.
    return (model.q_wp[m, d, h] + 
            model.q_eb[m, d, h] + 
            model.q_wkk[m, d, h] + 
            model.SolarGain[m, d, h] + 
            model.q_uit_buffer[m, d, h]) == \
           (vraag_verlies + vraag_massa + model.q_unused[m, d, h] + model.q_verdampingskoeling[m, d, h] +
            model.q_koeling[m, d, h] + model.q_naar_buffer[m, d, h])

model.serre_balans_con = aml.Constraint(model.TimePoints, rule=serre_balans_rule)

# --- 2. DE BUFFER BALANS (DIT IS DE 'GEBRUIKTE' BALANS) ---
def buffer_balans_rule(model, m, d, h):
    current_idx = (m, d, h)
    pos = ordered_time.index(current_idx)
    prev_soc = (soc_start * (1 - buffer_verlies)) if pos == 0 else (model.soc[ordered_time[pos-1]] * (1 - buffer_verlies))
    
    # Hier koppelen we de variabele 'soc' aan de in- en uitstroom
    return model.soc[m, d, h] == prev_soc + model.q_naar_buffer[m, d, h] - model.q_uit_buffer[m, d, h]

model.buffer_balans_con = aml.Constraint(model.TimePoints, rule=buffer_balans_rule)

# --- 3. DE ANTI-ZON-IN-BUFFER REGEL ---
def no_solar_to_buffer_rule(model, m, d, h):
    # Enkel warmte van WP, EB of WKK mag de buffer in. 
    # Als deze op 0 staan (zomer), kan de buffer niet laden met zon.
    return model.q_naar_buffer[m, d, h] <= (model.q_wp[m, d, h] + 
                                            model.q_eb[m, d, h] + 
                                            model.q_wkk[m, d, h])

model.anti_solar_con = aml.Constraint(model.TimePoints, rule=no_solar_to_buffer_rule)


# --- Capaciteitstarief ---

maanden_in_data = sorted(list(set(m for (m, d, h) in model.TimePoints)))
model.M = aml.Set(initialize=maanden_in_data)
model.Pmax = aml.Var(model.M, domain=aml.NonNegativeReals)


def monthly_peak_rule(model, m, d, h):
    return model.Pmax[m] >=  model.grid_import[m,d,h]

model.monthly_peak_con = aml.Constraint(model.TimePoints, rule=monthly_peak_rule)

# --- WKK Logica ---

def wkk_output_limit_rule(model, m, d, h):
    return model.q_wkk[m, d, h] <= model.wkk_aan[m, d, h] * max_cap_wkk
model.wkk_limit_con = aml.Constraint(model.TimePoints, rule=wkk_output_limit_rule)

def wkk_min_output_rule(model, m, d, h):
    return model.q_wkk[m, d, h] >= model.wkk_aan[m, d, h] * min_vermogen_wkk
model.wkk_min_con = aml.Constraint(model.TimePoints, rule=wkk_min_output_rule)

def wkk_start_logic_rule(model, m, d, h):
    current_idx = (m, d, h)
    pos = ordered_time.index(current_idx)
    if pos == 0:
        return model.wkk_start[m, d, h] >= model.wkk_aan[m, d, h]
    prev_idx = ordered_time[pos-1]
    return model.wkk_start[m, d, h] >= model.wkk_aan[m, d, h] - model.wkk_aan[prev_idx]

model.wkk_start_con = aml.Constraint(model.TimePoints, rule=wkk_start_logic_rule)

unieke_dagen = sorted(list(set((m, d) for (m, d, h) in model.TimePoints)))
def daily_start_limit_rule(model, target_m, target_d):
    starts_op_dag = sum(model.wkk_start[m, d, h] for (m, d, h) in model.TimePoints if m == target_m and d == target_d)
    return starts_op_dag <= 2
model.wkk_dag_limiet = aml.Constraint(unieke_dagen, rule=daily_start_limit_rule)

# --- WKK Efficiency (Willans-lijn) ---
max_cap_elec = max_cap_wkk * (wkk_elec_eff_nom / wkk_warmte_eff) 
eta_100 = 0.07857 * 1.0 + 0.2864  
eta_30  = 0.07857 * 0.3 + 0.2864  
gas_100 = max_cap_elec / eta_100
gas_30  = (max_cap_elec * 0.3) / eta_30
coeff_a = (gas_100 - gas_30) / (max_cap_elec - max_cap_elec * 0.3)
coeff_b = gas_100 - coeff_a * max_cap_elec


'''--- constraint: carbon emmissions ---'''

BIGM_GRID = 1800       # grootste piek + marge

def import_limit_rule(model, m, d, h):
    return model.grid_import[m,d,h] <= BIGM_GRID * model.grid_mode[m,d,h]

def export_limit_rule(model, m, d, h):
    return model.grid_export[m,d,h] <= BIGM_GRID * (1 - model.grid_mode[m,d,h])

model.import_limit_con = aml.Constraint(model.TimePoints, rule=import_limit_rule)
model.export_limit_con = aml.Constraint(model.TimePoints, rule=export_limit_rule)


def elektriciteits_balans_rule(model, m, d, h):

    p_elec_wkk = (model.q_wkk[m,d,h] * (wkk_elec_eff_nom / wkk_warmte_eff))
    p_cons_totaal = (model.q_wp[m,d,h] / model.COP[m,d,h] + model.q_koeling[m,d,h] / model.EER[m,d,h]
                     + model.q_eb[m,d,h] / eb_eff + model.q_verdampingskoeling[m,d,h] / 100)
    productie = p_elec_wkk + model.PV_Gen[m,d,h]
    return ( productie + model.grid_import[m,d,h] == p_cons_totaal + model.grid_export[m,d,h])

model.elec_balance_con = aml.Constraint( model.TimePoints,rule=elektriciteits_balans_rule )

def total_carbon_rule(model):

    total_co2 = 0

    for (m,d,h) in model.TimePoints:
        p_elec_wkk = model.q_wkk[m,d,h] * ( wkk_elec_eff_nom / wkk_warmte_eff )
        carbon_net = ( model.grid_import[m,d,h] * model.CO2_Intensity[m,d,h] )
        gas_kW = ( coeff_a * p_elec_wkk + model.wkk_aan[m,d,h] * coeff_b )
        carbon_wkk = gas_kW  * carbon_emission_wkk
        total_co2 += carbon_net + carbon_wkk
    return total_co2 <= max_carbon_emission

model.carbon_limit_con = aml.Constraint(rule=total_carbon_rule)


    
''' ----------------------------------- DOELFUNCTIE ----------------------------------------------'''

def obj_rule(model):
    kosten_operatie = 0
    for (m, d, h) in model.TimePoints:
        p_elec_wkk = (model.q_wkk[m,d,h] * (wkk_elec_eff_nom / wkk_warmte_eff))
        gas_kW = (coeff_a * p_elec_wkk) + (model.wkk_aan[m, d, h] * coeff_b)
        gas_m3 = gas_kW / 9.16
        kosten_water = model.q_verdampingskoeling[m,d,h]/0.7*5.7/1000     # 0.7 kW per liter en 0.25 euro/m^3
        kosten_gas = gas_m3 * gas_prijs
        kosten_stroom_netto = model.grid_import[m,d,h] * (model.Price[m, d, h] + A_value ) - model.grid_export[m,d,h] * (model.Price[m,d,h] - A_value )
        kosten_operatie += kosten_gas + kosten_stroom_netto + kosten_water
    piek_kosten = sum(model.Pmax[maand] for maand in model.M) * capaciteitstarief_prijs
    
    # Capex + onderhoud
    totaalkost_wp = model.max_cap_wp*124000/128                              # kostencurve
    geanualiseerde_kost_wp = totaalkost_wp*(i*(1+i)**n)/((1+i)**n-1)
    onderhoud_wp = geanualiseerde_kost_wp*0.05
    
    totaal_q_eb = sum(model.q_eb[m, d, h] for (m, d, h) in model.TimePoints)
    totaalkost_eb = model.max_cap_eb*170                                     
    geanualiseerde_kost_eb = totaalkost_eb*(i*(1+i)**n)/((1+i)**n-1)
    onderhoud_eb = model.max_cap_eb*1.16+ totaal_q_eb*0.0005                 
    
    totaal_q_wkk = sum(model.q_wkk[m, d, h] for (m, d, h) in model.TimePoints)
    onderhoud_wkk = totaal_q_wkk*0.007
    
    return kosten_operatie + piek_kosten + geanualiseerde_kost_wp + onderhoud_wp + geanualiseerde_kost_eb + onderhoud_eb + onderhoud_wkk

model.obj = aml.Objective(rule=obj_rule, sense=aml.minimize)



''' ----------------------------------- SOLVE ----------------------------------------------------'''

solver = SolverFactory('gurobi')
#solver.options['mipgap'] = 0.05
results = solver.solve(model, tee=True)

''' ----------------------------------- RESULTATEN PRINTEN --------------------------------------'''

print(f"\n{'Datum (M/D/H)':<15} | {'Zon(kW)':<8} | {'Vraag':<8} | {'WKK':<8} | {'WP':<8} | {'EB':<8} | {'Buffer':<8}")
print("-" * 85)

for (m, d, h) in sorted(model.TimePoints):
    # Haal de geoptimaliseerde temperatuur op
    t_opt = aml.value(model.T_binnen[m, d, h])
    vraag_nu = (t_opt - model.Temp[m, d, h]) * warmteverlies
    
    print(f"{f'{m:02d}-{d:02d} {h:02d}:00':<16}| {t_opt:<5.1f}°C | {vraag_nu:<8.1f} | "
          f"{aml.value(model.q_wkk[m,d,h]):<8.0f} | {aml.value(model.q_wp[m,d,h]):<8.0f} | "
          f"{aml.value(model.q_eb[m,d,h]):<8.0f} | {aml.value(model.soc[m,d,h]):<8.0f}")
    
print("-" * 85)
print(f"Totale jaarlijkse kosten: €{aml.value(model.obj):.2f}")

# Print ook de pieken per maand
for m_idx in model.M:
    print(f"Piek maand {m_idx}: {aml.value(model.Pmax[m_idx]):.2f} kW")
    
print("-" * 85)
# Onderaan bij de resultaten:
print(f"Geoptimaliseerde capaciteit WP: {aml.value(model.max_cap_wp):.2f} kW")
print(f"Geoptimaliseerde capaciteit EB: {aml.value(model.max_cap_eb):.2f} kW")
kosten_onderhoud_aankoop_wp =  aml.value( (model.max_cap_wp*124000/128) * (i*(1+i)**n)/((1+i)**n-1) * 1.05 )
print(f"Kosten WP (aankoop en onderhoud): {kosten_onderhoud_aankoop_wp:.2f} euro")
totale_q_eb = sum(
    aml.value(model.q_eb[m,d,h])
    for (m,d,h) in model.TimePoints)
kosten_onderhoud_aankoop_eb = aml.value( (model.max_cap_eb*170) * (i*(1+i)**n)/((1+i)**n-1) +  aml.value(model.max_cap_eb)*1.16 + totale_q_eb*0.0005)
print(f"Kosten eb (aankoop en onderhoud): {kosten_onderhoud_aankoop_eb:.2f} euro")
onderhoud_wkk = sum(aml.value(model.q_wkk[m, d, h]) for (m, d, h) in model.TimePoints)*0.007
print(f"Kosten wkk (enkel onderhoud): {onderhoud_wkk:.2f} euro")

totale_q_wkk = sum(
    aml.value(model.q_wkk[m,d,h])
    for (m,d,h) in model.TimePoints)

print(f"Totale q_wkk : {totale_q_wkk:.2f}")

totale_co2 = sum(
    aml.value(model.grid_import[m,d,h]) * aml.value(model.CO2_Intensity[m,d,h]) 
    + ( ( coeff_a * (aml.value(model.q_wkk[m,d,h]) * ( wkk_elec_eff_nom / wkk_warmte_eff )) 
         + aml.value(model.wkk_aan[m,d,h]) * coeff_b ) * carbon_emission_wkk )
    for (m,d,h) in model.TimePoints)

print(f"Totale CO2 uitstoot: {totale_co2:.2f} kg CO2")


''' ----------------------------------- CSV FILE VOOR GRAFIEKEN MAKEN -----------------------------------------'''

result_data = []
for (m, d, h) in sorted(model.TimePoints):
    # --- 1. Haal de technische waarden op ---
    q_wp_val = aml.value(model.q_wp[m, d, h])
    q_eb_val = aml.value(model.q_eb[m, d, h])
    q_wkk_val = aml.value(model.q_wkk[m, d, h])
    q_solar_val = aml.value(model.SolarGain[m, d, h])
    q_unused_val = aml.value(model.q_unused[m, d, h])
    q_active_cooling_val = aml.value(model.q_koeling[m, d, h])          #via warmtepomp
    soc_val = aml.value(model.soc[m, d, h])
    t_binnen_val = aml.value(model.T_binnen[m, d, h])
    t_buiten_val = aml.value(model.Temp[m, d, h])
    q_verdampingskoeling_val = aml.value(model.q_verdampingskoeling[m,d,h]) 
    Carbon_intensity = aml.value(model.CO2_Intensity[m, d, h]) 
    grid_import =  aml.value(model.grid_import[m,d,h])
    grid_export =  aml.value(model.grid_export[m,d,h])
    
    # --- 2. Kostenberekeningen ---
    stroomprijs_nu = aml.value(model.Price[m, d, h])
    
    # Warmtepomp kosten
    p_cons_wp = q_wp_val / aml.value(model.COP[m, d, h]) + q_active_cooling_val / aml.value(model.EER[m, d, h])
    kosten_wp = p_cons_wp * (stroomprijs_nu + A_value )
    
    # E-Boiler kosten
    p_cons_eb = q_eb_val / eb_eff
    kosten_eb = p_cons_eb * ( stroomprijs_nu + A_value ) 
    
    # WKK Kosten & Opbrengsten
    p_elec_wkk = q_wkk_val * (wkk_elec_eff_nom / wkk_warmte_eff)
    gas_kW = (coeff_a * p_elec_wkk) + (aml.value(model.wkk_aan[m, d, h]) * coeff_b)
    kosten_gas_wkk = (gas_kW / 9.16) * gas_prijs
    opbrengst_stroom_wkk = p_elec_wkk * ( stroomprijs_nu - A_value )
    netto_kosten_wkk = kosten_gas_wkk - opbrengst_stroom_wkk
    
    # verdampingskoeling kosten
    p_cons_verdamping = q_verdampingskoeling_val/100*( stroomprijs_nu + A_value )
    waterverbuik = q_verdampingskoeling_val/0.7*5.7/1000
    # PV Opbrengsten
    opbrengst_pv = aml.value(model.PV_Gen[m, d, h]) * ( stroomprijs_nu - A_value )
    
    
    # --- 3. Alles in één grote dictionary ---
    result_data.append({
            'Maand': m, 
            'Dag': d, 
            'Uur': h,
            # Techniek
            'T_buiten': t_buiten_val,
            'T_binnen': t_binnen_val,
            'Q_wp': q_wp_val,
            'Q_eb': q_eb_val,
            'Q_wkk': q_wkk_val,
            'Q_solar': q_solar_val,
            'Q_unused': q_unused_val,
            'Q_verdamping': q_verdampingskoeling_val,
            'SOC': soc_val,
            'Q_cooling': q_active_cooling_val,
            # Nieuwe parameters voor de Carbon Calculator
            'Hourly_COP': aml.value(model.COP[m, d, h]),
            'Hourly_EER': aml.value(model.EER[m, d, h]),
            # Kosten & Prijzen
            'Stroomprijs': stroomprijs_nu,
            'Kosten_WP': kosten_wp,
            'Kosten_EB': kosten_eb,
            'Kosten_WKK_Netto': netto_kosten_wkk,
            'Kosten_verdamping': p_cons_verdamping + waterverbuik, 
            'Opbrengst_PV': -opbrengst_pv,
            'Totaal_per_uur': kosten_wp + kosten_eb + netto_kosten_wkk - opbrengst_pv + p_cons_verdamping + waterverbuik,
            'Carbon_wkk': gas_kW * carbon_emission_wkk ,
            'Carbon_net': grid_import * Carbon_intensity
        })
    
    
# Maak een tijdstempel aan (bijv. 20240524_143005)
timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")

# Definieer de bestandsnaam met de tijdstempel
csv_bestandsnaam = f"simulatie_resultaten_{timestamp_str}.csv"

df_results = pd.DataFrame(result_data)
df_results.to_csv(csv_bestandsnaam, index=False)
print(f"Gedetailleerde resultaten opgeslagen in: {csv_bestandsnaam}")

#------ extra file met variables ----------


log_bestandsnaam = f"simulatie_summary_{timestamp_str}.txt"

with open(log_bestandsnaam, "w") as f:
    f.write("=== SIMULATIE SAMENVATTING ===\n")
    f.write(f"Run uitgevoerd op: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

    f.write("--- INPUT PARAMETERS ---\n")
    f.write(f"Gasprijs: {gas_prijs} €/m3\n")
    f.write(f"Max CO2 limiet: {max_carbon_emission} kg\n")
    f.write(f"Buffer capaciteit: {buffer_max} kWh\n\n")
    f.write(f"min temp dag: {T_serre_min_dag} kWh\n\n")
    f.write(f"max temp dag: {T_serre_max_dag} kWh\n\n")
    f.write(f"min temp nacht: {T_serre_min_nacht} \n\n")
    f.write(f"max temp nacht: {T_serre_max_nacht} \n\n")
    f.write(f"5kWh vermenigvuldigd met : {schaling_tov_vijf_kWH} \n\n")
    f.write(f"Schermen reductie 's nachts (1 is uit): {schermen_nacht_reduction} \n\n")
    f.write(f"Schermen stralingsreductie (1 is uit) : {g_screen} \n\n")
    
    
    f.write("--- OPTIMALISATIE RESULTATEN ---\n")
    f.write(f"Totale kosten (Doelfunctie): €{aml.value(model.obj):.2f}\n")
    f.write(f"Geoptimaliseerde capaciteit WP: {aml.value(model.max_cap_wp):.2f} kW\n")
    f.write(f"Geoptimaliseerde capaciteit EB: {aml.value(model.max_cap_eb):.2f} kW\n")
    f.write(f"Totale CO2 uitstoot: {totale_co2:.2f} kg CO2\n")
    f.write(f"Totaal geproduceerde warmte WKK: {totale_q_wkk:.2f} kWh\n\n")
    f.write(f"Totale kosten aankoop en onderhoud eboiler : €{kosten_onderhoud_aankoop_eb:.2f}\n")
    f.write(f"Totale kosten aankoop en onderhoud warmtepomp : €{kosten_onderhoud_aankoop_wp:.2f}\n")
    f.write(f"Totale kosten onderhoud wkk : €{onderhoud_wkk:.2f}\n")
    
    f.write("--- MAANDELIJKSE PIEKEN (kW) ---\n")
    for m_idx in model.M:
        f.write(f"Maand {m_idx}: {aml.value(model.Pmax[m_idx]):.2f} kW\n")

print(f"Samenvatting opgeslagen in: {log_bestandsnaam}")


import winsound
import time

notes = [
    (523, 200),  # C
    (659, 200),  # E
    (784, 400),  # G
]

for freq, dur in notes:
    winsound.Beep(freq, dur)
    time.sleep(0.05)
import math

def calculate_greenhouse_losses(
    total_area_m2=10000, 
    width_m=100, 
    span_width_m=3.0, 
    height_gutter_m=5.3, 
    height_ridge_m=6.0,
    t_indoor=25, 
    t_outdoor=15, 
    t_ground_avg=10,
    u_roof=5.8, 
    u_walls=5.8, 
    u_floor=0.5
):
    """
    Calculates transmission heat losses (Q_tra) and UA value for a Venlo-style greenhouse.
    """
    # 1. Geometry Calculations
    # Calculate length and actual span width for Venlo-style geometry
    length_m = total_area_m2 / width_m
    num_spans = round(width_m / span_width_m)
    actual_span_width = width_m / num_spans 
    
    # Pythagoras for slope length: sqrt((1/2 span)^2 + (ridge-gutter height)^2)
    slope_length = math.sqrt((actual_span_width / 2)**2 + (height_ridge_m - height_gutter_m)**2)
    
    # 2. Surface Area Calculations (A_i)
    a_roof = 2 * slope_length * length_m * num_spans
    a_sides = 2 * (length_m * height_gutter_m)
    a_gable_rect = 2 * (width_m * height_gutter_m)
    a_gable_peaks = 2 * num_spans * (0.5 * actual_span_width * (height_ridge_m - height_gutter_m))
    a_walls_total = a_sides + a_gable_rect + a_gable_peaks
    a_floor = total_area_m2
    
    # 3. Heat Loss Coefficient Calculation (UA)
    # UA total is the sum of (U * Area) for all components
    ua_roof = u_roof * a_roof
    ua_walls = u_walls * a_walls_total
    ua_floor = u_floor * a_floor
    ua_total = ua_roof + ua_walls + ua_floor

    # 4. Energy Loss Calculation (Q_dot = U * A * deltaT)
    delta_t_air = t_indoor - t_outdoor
    delta_t_ground = t_indoor - t_ground_avg
    
    q_total_watts = (ua_roof * delta_t_air) + (ua_walls * delta_t_air) + (ua_floor * delta_t_ground)
    
    return {
        "Total Loss (kW)": round(q_total_watts / 1000, 2),
        "UA Value (W/°C)": round(ua_total, 2),
        "Roof Area (m2)": round(a_roof, 2),
        "Wall Area (m2)": round(a_walls_total, 2),
        "Number of Spans": num_spans,
        "Length (m)": round(length_m, 2),
        "t_indoor": t_indoor,
        "total_area": total_area_m2
    }

def calculate_thomas_more_complete(
    material_choice="Enkel glas (praktijk)",
    screen_choice="-",
    total_area_m2=10000, 
    width_m=100, 
    span_width_m=6.4, # Matches 'Afmeting tralie' in your image
    t_indoor=18.0, 
    t_outdoor=-2.0, 
    num_pipes_per_span=10,
    pipe_diameter_mm=51.0,
    t_supply=55.0,
    t_return=45.0,
    boiler_efficiency=0.95,
    gas_calorific_value=10.2
):
    """
    Independent Thomas More model with integrated U-value lookup table 
    and complete heating system analysis.
    """
    
    # --- TABLE: U-WAARDEN (from afbeelding.png) ---
    # Nested dictionary: [Material][Screen] = U-value
    u_table = {
        "Enkel glas (theorie)": {"-": 7.42},
        "Enkel glas (praktijk)": {"-": 5.8, "AC": 4.44},
        "Dubbelwandige kunstofplaat": {"-": 3.61, "AC": 2.93},
        "Enkel glas": {
            "Zonreflectie, 1/4 alu": 3.86,
            "Zonreflectie, 1/2 alu": 3.45,
            "Zonreflectie, 3/4 alu": 2.99,
            "Donker, alu top": 2.52
        },
        "Isolerend gecoat glas": {"AC": 3.74}
    }

    # Extract the U-value based on user choice
    # Defaults to 5.80 if the choice combination is not found
    try:
        u_value = u_table[material_choice][screen_choice]
    except KeyError:
        u_value = 5.80 

    # --- 1. GEOMETRY CALCULATIONS ---
    # Calculate greenhouse length and number of spans
    length_m = total_area_m2 / width_m
    num_spans = round(width_m / span_width_m)
    
    # --- 2. TRANSMISSION LOSS (Section I: Bedrijfsgegevens) ---
    # Formula: Power per m2 = U * (T_in - T_out)
    delta_t_air = t_indoor - t_outdoor
    q_required_wm2 = u_value * delta_t_air
    q_total_kw = (q_required_wm2 * total_area_m2) / 1000

    # --- 3. HEATING EMISSION (Section II & III: Warmteafgifte) ---
    # Buistemperatuur: Average of supply and return
    t_pipe_avg = (t_supply + t_return) / 2
    temp_bridge_dt = t_pipe_avg - t_indoor
    
    # Total surface area of the pipes
    total_pipe_length = num_pipes_per_span * num_spans * length_m
    pipe_surface_area_m2 = math.pi * (pipe_diameter_mm / 1000) * total_pipe_length
    
    # Heat split (Convection ~4.2, Radiation ~4.3)
    h_conv, h_rad = 4.2, 4.3 
    q_conv_wm2 = (pipe_surface_area_m2 * h_conv * temp_bridge_dt) / total_area_m2
    q_rad_wm2 = (pipe_surface_area_m2 * h_rad * temp_bridge_dt) / total_area_m2
    q_total_emission_wm2 = q_conv_wm2 + q_rad_wm2
    
    # --- 4. FUEL & BOILER (Section IV: Brandstof) ---
    # Ketelvermogen: Accounts for efficiency
    boiler_power_kw = q_total_kw / boiler_efficiency
    # Gasverbruik: Power / Calorific value
    gas_usage_nm3h = boiler_power_kw / gas_calorific_value
    
    # Status check: Temperatuuroverbrugging DT
    status = "OK" if q_total_emission_wm2 >= q_required_wm2 else "Niet Ok"

    return {
        "Selected U-Value": u_value,
        "I. Vermogen (W/m2)": round(q_required_wm2, 1),
        "I. Total Loss (kW)": round(q_total_kw, 1),
        "II. Buistemperatuur (°C)": round(t_pipe_avg, 1),
        "III. Convectiewarmte (W/m2)": round(q_conv_wm2, 1),
        "III. Stralingswarmte (W/m2)": round(q_rad_wm2, 1),
        "III. Totaal Emission (W/m2)": round(q_total_emission_wm2, 1),
        "III. Status": status,
        "IV. Ketelvermogen (kW)": round(boiler_power_kw, 1),
        "IV. Gasverbruik (Nm3/u)": round(gas_usage_nm3h, 1)
    }

# --- Example Usage ---
# Setting values to match 'Serre 4' from your image
results = calculate_thomas_more_complete(
    material_choice="Enkel glas (praktijk)",
    screen_choice="-",
    t_indoor=18.0,
    t_outdoor=-2.0,
    span_width_m=6.4
)

# --- Example Usage ---
print("--- Independent Thomas More System Analysis ---")
final_results = calculate_thomas_more_complete(
    total_area_m2=10000, 
    width_m=80, 
    t_outdoor=-2.0, 
    t_indoor=18.0
)

for key, value in final_results.items():
    print(f"{key}: {value}")
    
losses = calculate_greenhouse_losses(total_area_m2=10000, width_m=80, t_outdoor=-2.0, t_indoor=18.0)


print("--- Greenhouse Complete Thermal Analysis ---")
for k, v in losses.items(): print(f"{k}: {v}")
print("-" * 40)

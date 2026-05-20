import os
import re
import pandas as pd


def bereken_exacte_opex_willans():
    # =========================================================================
    # --- VERVANG HIERONDER DE BESTANDSNAMEN VAN JOUW RUN ---
    # =========================================================================
    csv_bestandsnaam = "Base_case.csv"
    txt_bestandsnaam = "Base_case.txt"
    # =========================================================================

    if not os.path.exists(csv_bestandsnaam) or not os.path.exists(
        txt_bestandsnaam
    ):
        print("Fout: CSV of TXT bestand niet gevonden. Controleer de namen.")
        return

    print(f"Analyseert met Willans-lijn:\n -> {txt_bestandsnaam}\n -> {csv_bestandsnaam}\n")

    # 1. Haal de totalen uit de TXT file
    totaal_doelfunctie = 0.0
    kost_eb = 0.0
    kost_wp = 0.0
    kost_wkk_onderhoud = 0.0

    with open(txt_bestandsnaam, "r") as f:
        txt_content = f.read()
        totaal_match = re.search(
            r"Totale kosten \(Doelfunctie\):\s*€?\s*([\d\.]+)", txt_content
        )
        eb_match = re.search(
            r"Totale kosten aankoop en onderhoud eboiler\s*:\s*€?\s*([\d\.]+)",
            txt_content,
        )
        wp_match = re.search(
            r"Totale kosten aankoop en onderhoud warmtepomp\s*:\s*€?\s*([\d\.]+)",
            txt_content,
        )
        wkk_match = re.search(
            r"Totale kosten onderhoud wkk\s*:\s*€?\s*([\d\.]+)", txt_content
        )

        if totaal_match:
            totaal_doelfunctie = float(totaal_match.group(1))
        if eb_match:
            kost_eb = float(eb_match.group(1))
        if wp_match:
            kost_wp = float(wp_match.group(1))
        if wkk_match:
            kost_wkk_onderhoud = float(wkk_match.group(1))

    # Totale operationele kosten (verbruikskosten)
    totale_ware_opex = (
        totaal_doelfunctie - kost_eb - kost_wp - kost_wkk_onderhoud
    )

    # 2. Lees CSV in voor de uurlijkse profielen
    df = pd.read_csv(csv_bestandsnaam)

    # --- EXACTE COËFFICIËNTEN UIT JOUW MODEL ---
    gas_prijs = 0.5285
    A_value = 0.009
    wkk_warmte_eff = 0.50
    wkk_elec_eff_nom = 0.35
    max_cap_wkk = 1200
    eb_eff = 0.996

    # Willans-lijn berekening (exact gekopieerd uit jouw Pyomo code)
    max_cap_elec = max_cap_wkk * (wkk_elec_eff_nom / wkk_warmte_eff)
    eta_100 = 0.07857 * 1.0 + 0.2864
    eta_30 = 0.07857 * 0.3 + 0.2864
    gas_100 = max_cap_elec / eta_100
    gas_30 = (max_cap_elec * 0.3) / eta_30
    coeff_a = (gas_100 - gas_30) / (max_cap_elec - max_cap_elec * 0.3)
    coeff_b = gas_100 - coeff_a * max_cap_elec

    # --- INITIALISATIE TELLER ---
    pure_gaskost_wkk = 0.0
    wkk_stroom_waarde_totaal = 0.0

    # --- WATER ---
    opex_water = (df["Q_verdamping"] / 0.7 * 5.7 / 1000).sum()

    # --- LOPEN DOOR DE UREN VOOR DE EXACTE BALANS ---
    for idx, row in df.iterrows():
        q_wkk_val = row["Q_wkk"]

        # Bepaal het elektrisch vermogen van de WKK in dit uur
        p_elec_wkk_val = q_wkk_val * (wkk_elec_eff_nom / wkk_warmte_eff)

        # Reconstrueer de binaire status (wkk_aan) op basis van de output
        wkk_aan_val = 1.0 if q_wkk_val > 0.01 else 0.0

        # EXACTE GAS BEREKENING VOLGENS DE WILLANS-LIJN
        gas_kW = (coeff_a * p_elec_wkk_val) + (wkk_aan_val * coeff_b)
        gas_m3 = gas_kW / 9.16
        pure_gaskost_wkk += gas_m3 * gas_prijs

        # --- REKENING HOUDEN MET DE STROOMWAARDE ---
        if q_wkk_val > 0.01:
            # Bereken het totale interne verbruik van de installaties in dit uur
            p_cons_totaal = (
                row["Q_wp"] / row["Hourly_COP"]
                + row["Q_cooling"] / row["Hourly_EER"]
                + row["Q_eb"] / eb_eff
                + row["Q_verdamping"] / 100
            )

            da_prijs = row["Stroomprijs"]

            # Splitsing interne consumptie vs export
            wkk_zelf_gebruikt = min(p_elec_wkk_val, p_cons_totaal)
            wkk_geexporteerd = max(0.0, p_elec_wkk_val - p_cons_totaal)

            # Waarde bepalen conform jouw regels
            waarde_intern = wkk_zelf_gebruikt * (da_prijs + A_value)
            waarde_export = wkk_geexporteerd * (da_prijs - A_value)

            wkk_stroom_waarde_totaal += waarde_intern + waarde_export

    # Netto gaskost (Gas inkoop min de waarde van de elektriciteit)
    netto_gas_opex = pure_gaskost_wkk - wkk_stroom_waarde_totaal

    # Restmethode voor de net-elektriciteit (inclusief capaciteitstarief)
    opex_elektriciteit_net = totale_ware_opex - netto_gas_opex - opex_water

    # 4. Print de exacte resultaten
    print("=" * 55)
    print("   EXACTE OPEX BREAKDOWN ")
    print("=" * 55)
    print(f"WARE TOTALE OPEX (Uit TXT gefilterd): € {totale_ware_opex:.2f}")
    print("-" * 55)
    print(f"Gas (Netto WKK-kost):                 € {netto_gas_opex:>10.2f}")
    print(f"  > Pure Gasinkoop (Willans-lijn):   € {pure_gaskost_wkk:.2f}")
    print(
        f"  > Afgetrokken stroomwaarde:       -€ {wkk_stroom_waarde_totaal:.2f}"
    )
    print(f"Elektriciteit (Netto Netkost + Piek): € {opex_elektriciteit_net:>10.2f}")
    print(f"Water (Verdampingskoeling):          € {opex_water:>10.2f}")
    print("=" * 55)

    if totale_ware_opex > 0:
        print("\nProcentuele verdeling van de OPEX:")
        print(f"Gas (Netto):   { (netto_gas_opex / totale_ware_opex) * 100:.1f}%")
        print(
            f"Elektriciteit: { (opex_elektriciteit_net / totale_ware_opex) * 100:.1f}%"
        )
        print(f"Water:         { (opex_water / totale_ware_opex) * 100:.1f}%")
# =========================================================================
    # --- NIEUW: SCHRIJF RESULTATEN WEG NAAR DE TXT FILE ---
    # =========================================================================
    with open(txt_bestandsnaam, "a") as f_out:
        f_out.write("\n")
        f_out.write("=" * 55 + "\n")
        f_out.write("   EXACTE OPEX BREAKDOWN \n")
        f_out.write("=" * 55 + "\n")
        f_out.write(
            f"Totale operationele kosten (Ware OPEX): € {totale_ware_opex:.2f}\n"
        )
        f_out.write("-" * 55 + "\n")
        f_out.write(
            f"Opex Gas (Netto WKK-kost)              : € {netto_gas_opex:.2f}\n"
        )
        f_out.write(
            f"  > Pure Gasinkoop                     : € {pure_gaskost_wkk:.2f}\n"
        )
        f_out.write(
            f"  > Afgetrokken stroomwaarde           : € -{wkk_stroom_waarde_totaal:.2f}\n"
        )
        f_out.write(
            f"Opex Elektriciteit (Netto Net + Piek)  : € {opex_elektriciteit_net:.2f}\n"
        )
        f_out.write(
            f"Opex Water (Verdampingskoeling)        : € {opex_water:.2f}\n"
        )
        f_out.write("=" * 55 + "\n")

        if totale_ware_opex > 0:
            f_out.write("Procentuele verdeling:\n")
            f_out.write(
                f"  - Gas:         { (netto_gas_opex / totale_ware_opex) * 100:.1f}%\n"
            )
            f_out.write(
                f"  - Elektriciteit: { (opex_elektriciteit_net / totale_ware_opex) * 100:.1f}%\n"
            )
            f_out.write(
                f"  - Water:       { (opex_water / totale_ware_opex) * 100:.1f}%\n"
            )
        f_out.write("\n")

    print(f"\n[Succes] De resultaten zijn succesvol toegevoegd aan: {txt_bestandsnaam}")

if __name__ == "__main__":
    bereken_exacte_opex_willans()
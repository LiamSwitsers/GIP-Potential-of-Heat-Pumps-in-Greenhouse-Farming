# heatpump_model.py

class HeatPumpModel:
    def __init__(self, hp_type="ASHP", model_type="biquadratic", mode="heating"):
        self.model_type = model_type  # "carnot", "bilinear", "biquadratic"
        self.hp_type = hp_type        # "ASHP", "GSHP", "WSHP"
        self.mode = mode.lower()      # "heating" or "cooling"

        # === Select coefficients ===
        if hp_type == "ASHP":
            # Heating Coefficients (Vitocal 200-A Pro)
            self.h_bl = [6.10014, 0.15592, -0.05961, -0.00180]
            self.h_bq = [8.08240, 0.17148, -0.15272, 0.00094, 0.00097, -0.00217]
            
            # Cooling Coefficients (Viessmann EER)
            self.c_bl = [6.25085, 0.28184, -0.08333, -0.00427]
            self.c_bq = [8.06976, 0.25592, -0.18133, 0.00119, 0.00140, -0.00427]

        elif hp_type == "GSHP":
            self.h_bl = [5.5, 0.05, -0.045, -0.0005]
            self.h_bq = [5.5, 0.05, -0.045, 0.0002, -0.0007, -0.0008]
            self.c_bl = [6.0, 0.20, -0.07, -0.003]
            self.c_bq = [7.5, 0.20, -0.15, 0.001, 0.001, -0.003]

        elif hp_type == "WSHP":
            self.h_bl = [6.0, 0.04, -0.04, -0.0004]
            self.h_bq = [6.0, 0.04, -0.04, 0.00015, -0.0006, -0.0007]
            self.c_bl = [6.5, 0.15, -0.06, -0.002]
            self.c_bq = [7.0, 0.15, -0.12, 0.0008, 0.0008, -0.002]

        self.eta_sys = 1
        self.beta = 0.5 # Carnot factor
        self.COP_min = 1.5
        self.COP_max = 8.0

    def cop_carnot(self, T_amb, T_sink):
        T_source_K = T_amb + 273.15
        T_sink_K = T_sink + 273.15

        if self.mode == "heating":
            if T_sink_K <= T_source_K:
                return self.COP_min
            return self.beta * (T_sink_K / (T_sink_K - T_source_K))
        elif self.mode == "cooling":
            if T_source_K <= T_sink_K:
                return self.COP_max
            return self.beta * (T_sink_K / (T_source_K - T_sink_K))
        else:
            raise ValueError(f"Unknown mode: {self.mode}")

    def cop_bilinear(self, T_amb, T_sink):
        # Eenvoudige if-elif-else voor de coëfficiënten
        if self.mode == "heating":
            coef = self.h_bl
        elif self.mode == "cooling":
            coef = self.c_bl
        else:
            raise ValueError(f"Unknown mode: {self.mode}")
            
        return (coef[0] + coef[1]*T_amb + coef[2]*T_sink + coef[3]*T_amb*T_sink)

    def cop_biquadratic(self, T_amb, T_sink):
        # Eenvoudige if-elif-else voor de coëfficiënten
        if self.mode == "heating":
            coef = self.h_bq
        elif self.mode == "cooling":
            coef = self.c_bq
        else:
            raise ValueError(f"Unknown mode: {self.mode}")

        return (
            coef[0]
            + coef[1]*T_amb
            + coef[2]*T_sink
            + coef[3]*T_amb**2
            + coef[4]*T_sink**2
            + coef[5]*T_amb*T_sink
        )

    def __call__(self, T_amb, T_sink):
        if self.model_type == "carnot":
            val = self.cop_carnot(T_amb, T_sink)
        elif self.model_type == "bilinear":
            val = self.cop_bilinear(T_amb, T_sink)
        elif self.model_type == "biquadratic":
            val = self.cop_biquadratic(T_amb, T_sink)
        else:
            raise ValueError(f"Unknown model type: {self.model_type}")

        COP_eff = self.eta_sys * val
        return max(self.COP_min, min(COP_eff, self.COP_max))

    def cop(self, T_amb, T_sink):
        return self.__call__(T_amb, T_sink)

    def power_consumption(self, Q_load, T_amb, T_sink):
        return abs(Q_load) / self.__call__(T_amb, T_sink)
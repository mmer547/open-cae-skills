import argparse
import json
import math

p = argparse.ArgumentParser(
    description="Estimate inlet turbulence and first layer thickness from a prescribed skin friction coefficient."
)
for name in ["u", "length", "nu", "intensity", "scale", "cf", "yplus"]:
    p.add_argument("--" + name, type=float, required=True)
a = p.parse_args()
if any(x <= 0 or not math.isfinite(x) for x in vars(a).values()) or a.intensity > 1:
    p.error("positive inputs, intensity <=1")
ut = a.u * math.sqrt(a.cf / 2)
y = a.yplus * a.nu / ut
k = 1.5 * (a.u * a.intensity) ** 2
print(
    json.dumps(
        dict(
            Re=a.u * a.length / a.nu,
            u_tau_m_s=ut,
            center_m=y,
            first_layer_m=2 * y,
            k_m2_s2=k,
            epsilon_m2_s3=0.09**0.75 * k**1.5 / a.scale,
            omega_s_inv=math.sqrt(k) / (0.09**0.25 * a.scale),
            wall="resolved candidate" if a.yplus <= 1 else "verify wall treatment",
        ),
        allow_nan=False,
    )
)

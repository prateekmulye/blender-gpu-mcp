"""What things are made of: handbook values, SI units, typical room-temperature samples.

Real materials vary, organic ones by a factor of two or more, so treat these as a good
starting point, not as a datasheet. Each row says how the thing moves by default:
  solid   keeps its shape          sheet   bends, hardly stretches
  soft    squashes and jiggles     strand  hair, rope, wire
  plant   springs from its root    grains  pours and piles up
"""

# density kg/m3, Young's modulus Pa, Poisson ratio, friction (against a similar surface), bounce
# (share of the speed kept in a hard, slow hit), rolling resistance (share of the radius),
# damping (share of critical, for plants; 1/s for the rest), look: surface_material layer.
_M = lambda behaves, rho, E, nu, mu, e, roll=0.002, damp=1.0, organic=False, look=None, **k: dict(  # noqa: E731
    behaves=behaves, density=rho, young=E, poisson=nu, friction=mu, bounce=e, rolling=roll, damping=damp,
    organic=organic, look=look or {"preset": "plain"}, **k)

MATERIALS = {
    # -- metals
    "steel": _M("solid", 7850, 200e9, 0.29, 0.6, 0.6, 0.001, look={"preset": "steel"}),
    "aluminium": _M("solid", 2700, 69e9, 0.33, 0.6, 0.5, 0.001, look={"preset": "brushed_metal"}),
    "copper": _M("solid", 8960, 117e9, 0.34, 0.6, 0.45, 0.001, look={"preset": "copper"}),
    "gold": _M("solid", 19300, 79e9, 0.42, 0.5, 0.3, 0.001, look={"preset": "gold"}),
    "lead": _M("solid", 11340, 16e9, 0.44, 0.6, 0.1, 0.003, look={"preset": "plain", "color": [0.2, 0.21, 0.23], "metallic": 1.0, "roughness": 0.6}),
    # -- mineral
    "glass": _M("solid", 2500, 70e9, 0.22, 0.4, 0.65, 0.001, look={"preset": "glass"}),
    "ceramic": _M("solid", 2400, 70e9, 0.2, 0.45, 0.5, 0.002, look={"preset": "ceramic"}),
    "stone": _M("solid", 2700, 50e9, 0.25, 0.65, 0.35, 0.02, look={"preset": "stone"}),
    "marble": _M("solid", 2700, 55e9, 0.25, 0.5, 0.5, 0.002, look={"preset": "marble"}),
    "concrete": _M("solid", 2400, 30e9, 0.2, 0.7, 0.25, 0.01, look={"preset": "concrete"}),
    "brick": _M("solid", 1900, 15e9, 0.2, 0.7, 0.25, 0.01, look={"preset": "brick"}),
    "ice": _M("solid", 917, 9e9, 0.33, 0.04, 0.3, 0.001, look={"preset": "ice"}),
    # -- made
    "plastic": _M("solid", 1050, 2.5e9, 0.35, 0.35, 0.6, 0.003, look={"preset": "plastic"}),
    "rubber": _M("solid", 1100, 3e6, 0.49, 1.0, 0.8, 0.01, look={"preset": "rubber"}),
    "foam": _M("solid", 30, 2e5, 0.1, 0.6, 0.3, 0.03, look={"preset": "plain", "color": [0.82, 0.8, 0.74], "roughness": 0.95}),
    "balloon": _M("solid", 3.2, 1e6, 0.45, 0.8, 0.7, 0.02, look={"preset": "plastic", "color": [0.7, 0.03, 0.04], "roughness": 0.18}),
    # -- once alive, stiff
    "wood": _M("solid", 650, 11e9, 0.35, 0.45, 0.45, 0.005, organic=True, look={"preset": "wood"}),
    "cork": _M("solid", 200, 3e7, 0.05, 0.6, 0.55, 0.01, organic=True, look={"preset": "plain", "color": [0.45, 0.27, 0.13], "roughness": 0.9}),
    "bone": _M("solid", 1900, 17e9, 0.3, 0.4, 0.45, 0.005, organic=True, look={"preset": "plain", "color": [0.78, 0.72, 0.58], "roughness": 0.45}),
    "fruit": _M("solid", 850, 3e6, 0.35, 0.45, 0.35, 0.02, organic=True, look={"preset": "plain", "color": [0.5, 0.03, 0.02], "roughness": 0.3, "subsurface": 0.1}),
    # A dry leaf or a sheet of card that falls stiffly: thin solids flutter and tumble.
    "dry_leaf": _M("solid", 400, 5e7, 0.3, 0.5, 0.1, 0.05, organic=True, thickness=0.0003,
                   look={"preset": "plain", "color": [0.36, 0.13, 0.03], "roughness": 0.75}),
    "feather": _M("solid", 60, 5e7, 0.3, 0.5, 0.05, 0.05, organic=True, thickness=0.0006,
                  look={"preset": "plain", "color": [0.8, 0.78, 0.74], "roughness": 0.9, "sheen": 0.5}),
    # -- soft: E is the slow, small-strain value
    "muscle": _M("soft", 1060, 6e4, 0.45, 0.5, 0.1, 0.02, 12.0, True, {"preset": "plain", "color": [0.42, 0.05, 0.04], "roughness": 0.35, "subsurface": 0.2}),
    "flesh": _M("soft", 1050, 2.5e4, 0.45, 0.5, 0.1, 0.02, 10.0, True, {"preset": "skin"}),
    "fat": _M("soft", 920, 6e3, 0.45, 0.4, 0.1, 0.02, 8.0, True, {"preset": "plain", "color": [0.85, 0.66, 0.35], "roughness": 0.4, "subsurface": 0.3}),
    "jelly": _M("soft", 1050, 5e3, 0.45, 0.3, 0.1, 0.02, 3.0, True, {"preset": "plain", "color": [0.75, 0.05, 0.08], "roughness": 0.1, "transmission": 0.7}),
    "soft_rubber": _M("soft", 1100, 2e5, 0.45, 0.9, 0.5, 0.01, 3.0, False, {"preset": "rubber"}),
    "sponge": _M("soft", 40, 1.5e4, 0.2, 0.7, 0.2, 0.03, 20.0, False, {"preset": "plain", "color": [0.85, 0.62, 0.12], "roughness": 0.95}),
    # -- sheets: weight kg/m2, bend N m (flexural rigidity), stretch N/m
    "silk": _M("sheet", 1300, 0, 0, 0.25, 0, 0, 1.0, True, {"preset": "fabric", "color": [0.45, 0.03, 0.06], "roughness": 0.32, "depth": 0.00005, "sheen": 0.6},
               weight=0.07, bend=3e-6, stretch=800, thickness=0.0002, shear=0.08),
    "cotton": _M("sheet", 1500, 0, 0, 0.45, 0, 0, 2.0, True, {"preset": "fabric", "color": [0.7, 0.68, 0.62]}, weight=0.15, bend=8e-6, stretch=1500, thickness=0.0004, shear=0.08),
    "wool": _M("sheet", 1300, 0, 0, 0.5, 0, 0, 3.0, True, {"preset": "fabric", "color": [0.22, 0.2, 0.19], "sheen": 0.6}, weight=0.3, bend=2e-5, stretch=600, thickness=0.0015, shear=0.08),
    "denim": _M("sheet", 1500, 0, 0, 0.5, 0, 0, 3.0, True, {"preset": "fabric"}, weight=0.4, bend=6e-5, stretch=3000, thickness=0.0009, shear=0.08),
    "leather": _M("sheet", 900, 0, 0, 0.55, 0, 0, 4.0, True, {"preset": "leather"}, weight=0.9, bend=6e-4, stretch=8000, thickness=0.0012),
    "paper": _M("sheet", 800, 0, 0, 0.4, 0, 0, 3.0, True, {"preset": "plain", "color": [0.86, 0.85, 0.81], "roughness": 0.85}, weight=0.08, bend=3e-4, stretch=2e4, thickness=0.0001),
    "rubber_sheet": _M("sheet", 1100, 0, 0, 0.9, 0, 0, 3.0, False, {"preset": "rubber"}, weight=1.1, bend=2.5e-4, stretch=1500, thickness=0.001),
    "plastic_film": _M("sheet", 920, 0, 0, 0.3, 0, 0, 1.0, False, {"preset": "glass", "roughness": 0.15}, weight=0.02, bend=4e-7, stretch=4000, thickness=0.00002),
    # -- strands
    "hair": _M("strand", 1320, 4e9, 0.3, 0.3, 0, 0, 1.0, True, {"preset": "plain", "color": [0.05, 0.025, 0.012], "roughness": 0.35}, diameter=7e-5),
    "rope": _M("strand", 900, 2e7, 0.3, 0.6, 0, 0, 3.0, True, {"preset": "fabric", "color": [0.42, 0.3, 0.16]}),
    "wire": _M("strand", 7850, 200e9, 0.29, 0.4, 0, 0, 1.0, False, {"preset": "steel"}),
    "cable": _M("strand", 1800, 5e7, 0.3, 0.6, 0, 0, 3.0, False, {"preset": "rubber"}),
    # -- plants, green
    "grass": _M("plant", 700, 2e9, 0.3, 0.4, 0, 0, 0.06, True, {"preset": "plain", "color": [0.07, 0.17, 0.02], "roughness": 0.45, "subsurface": 0.1}, thickness=0.0005),
    "stem": _M("plant", 900, 5e8, 0.3, 0.4, 0, 0, 0.06, True, {"preset": "plain", "color": [0.1, 0.2, 0.04], "roughness": 0.5}, thickness=0.0005),
    "tree": _M("plant", 900, 9e9, 0.3, 0.6, 0, 0, 0.03, True, {"preset": "wood", "color": [0.17, 0.1, 0.055]}, thickness=0.0003),
    # -- grains: density of one grain
    "sand": _M("grains", 2650, 7e10, 0.2, 0.6, 0.1, 0.15, look={"preset": "sand"}),
    "gravel": _M("grains", 2650, 5e10, 0.2, 0.65, 0.15, 0.25, look={"preset": "stone"}),
    "soil": _M("grains", 1800, 1e8, 0.3, 0.65, 0.02, 0.25, organic=True, look={"preset": "dirt"}),
    "snow": _M("grains", 400, 1e7, 0.2, 0.5, 0.02, 0.3, look={"preset": "snow"}),
    "grain": _M("grains", 1400, 1e9, 0.3, 0.45, 0.2, 0.1, organic=True, look={"preset": "plain", "color": [0.7, 0.42, 0.1], "roughness": 0.5}),
}

# gravity m/s2, air kg/m3 at the surface
PLACES = {
    "earth": (9.80665, 1.204), "moon": (1.62, 0.0), "mars": (3.72, 0.020), "venus": (8.87, 65.0),
    "titan": (1.352, 5.4), "jupiter": (24.79, 0.16), "orbit": (0.0, 1.204), "vacuum": (0.0, 0.0),
}

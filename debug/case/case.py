# Tiny debug case (same mesh as examples/channel2d): ~20 pddtFoam steps + ~10 ddtFoam steps.
mesh = "mesh.msh"
scale = 0.001
pressure = 101325
temperature = 300
mixture = "H2-air"
phi = 1.0
ignition = dict(center=(0.01, 0.02, 0), radius=0.005, T=2500)
end_time = 4.5e-5
switch_time = 3e-5
write_every = 5e-6

# easyddt parameter file -- 200 x 40 mm closed 2-D channel, stoichiometric H2-air
mesh = "mesh.msh"
scale = 0.001                 # mesh is in mm -> metres
pressure = 101325             # Pa
temperature = 300             # K
mixture = "H2-air"            # only mixtures that have lookup tables
phi = 1.0                     # or: x_H2 = 0.2958  (H2 mole fraction)
# ignition kernel: SI metres (after scale); for 2-D meshes z is ignored
ignition = dict(center=(0.01, 0.02, 0), radius=0.005, T=2500)
end_time = 1e-3
write_every = 1e-5

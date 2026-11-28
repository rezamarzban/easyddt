from setuptools import setup, find_packages

setup(
    name="easyddt",
    version="0.1.0",
    description="Generate ready-to-run ddtFoam cases from one parameter file "
                "and one Gmsh mesh",
    packages=find_packages(exclude=["tests"]),
    package_data={"easyddt": ["data/h2-air/*", "data/templates/*/*/*"]},
    entry_points={"console_scripts": ["easyddt=easyddt.cli:main"]},
    zip_safe=False,
)

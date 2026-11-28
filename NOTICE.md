# Third-party material

`easyddt/data/` contains files copied unchanged from the **ddtFoam** tutorials
(F. Ettner, T. Sattelmayer, TU Munchen; https://sourceforge.net/projects/ddtfoam/):

* `h2-air/cTable`, `h2-air/tignTable` (from `cTable_fpT_07.csv`, `LOG_tignTable_fpT_09.csv`)
* `h2-air/OConaire.inp`, `h2-air/therm_extended.dat`
* `templates/*` (`fvSchemes`, `fvSolution`, `chemistryProperties`, ...)

ddtFoam is built on OpenFOAM and its sources carry GPL-3 headers. **Before you
publish this repository, confirm that redistributing these data files is
allowed under the ddtFoam licence, and choose a matching licence for easyddt
(GPL-3.0 is the safe choice).** GitHub's "Add a license" button offers it.

If you use ddtFoam in a publication, cite the works named in its `readme.pdf`
(F. Ettner, Ph.D. thesis, TU Munchen, 2013).

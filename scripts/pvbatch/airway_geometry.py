# pvbatch script for Case Study #2 geometry. Run on openfoam-gpu:
#   /usr/bin/pvbatch scripts/pvbatch/airway_geometry.py CASE.foam OUT.png
# Idealized, illustrative geometry — not patient-specific clinical data.
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "airway_geometry.png"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(reader, view)
display.Representation = "Surface With Edges"
view.ResetCamera()
view.CameraPosition = [0.08, -0.12, 0.08]
view.CameraFocalPoint = [0.0, 0.0, 0.08]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])

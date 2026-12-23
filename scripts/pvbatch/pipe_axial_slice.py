# pvbatch script for Case Study #1. Run on openfoam-gpu:
#   /usr/bin/pvbatch scripts/pvbatch/pipe_axial_slice.py CASE.foam OUT.png
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "axial_ux.png"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U", "p"]
UpdatePipeline()

slice_filter = Slice(Input=reader)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [5.0, 0.0, 0.0]
slice_filter.SliceType.Normal = [0.0, 0.0, 1.0]
UpdatePipeline()

view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 500]
display = Show(slice_filter, view)
ColorBy(display, ("CELLS", "U", "X"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.RescaleTransferFunction(0.0, 2.0)
view.ResetCamera()
view.CameraPosition = [5.0, 0.0, 4.0]
view.CameraFocalPoint = [5.0, 0.0, 0.0]
view.CameraViewUp = [0.0, 1.0, 0.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 500])

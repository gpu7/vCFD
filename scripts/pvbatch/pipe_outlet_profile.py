# pvbatch script for Case Study #1 outlet slice at x = 9 m.
#   /usr/bin/pvbatch scripts/pvbatch/pipe_outlet_profile.py CASE.foam OUT.png
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "outlet_ux.png"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U"]
UpdatePipeline()

slice_filter = Slice(Input=reader)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [9.0, 0.0, 0.0]
slice_filter.SliceType.Normal = [1.0, 0.0, 0.0]
UpdatePipeline()

view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [800, 800]
display = Show(slice_filter, view)
ColorBy(display, ("CELLS", "U", "X"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.RescaleTransferFunction(0.0, 2.0)
view.ResetCamera()
Render()
SaveScreenshot(out_png, view, ImageResolution=[800, 800])

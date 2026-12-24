# Where these files come from

`speed_limit_reader.mnn` is the speed limit sign reader from
[FrogPilot](https://github.com/FrogAi/FrogPilot), commit `bf17938`, unchanged. It is under the same
license as openpilot, in `LICENSE` at the top of this repository.

`mnn/` is two files of the [MNN](https://github.com/alibaba/MNN) 3.6.1 package from PyPI, unchanged, out of
the wheel for Python 3.12 on Linux aarch64
(sha256 `7278d6874a5e21837a58331497faf4852d5f8e57b5c79e1e934a3fa278a74575`):

- `_mnncengine.cpython-312-aarch64-linux-gnu.so`, Apache License 2.0, in `mnn/LICENSE.txt`
- `mnn.libs/libgomp-d22c30c5.so.1.0.0`, the GCC OpenMP runtime, GPL 3 with the
  [GCC Runtime Library Exception](https://www.gnu.org/licenses/gcc-exception-3.1.html)

They only load on Python 3.12, so they have to be replaced when openpilot moves to a newer one. Until then
the reader reports itself as not available and nothing else is affected.

`offline_map.capnp` and the map files it describes are from [mapd](https://github.com/pfeiferj/mapd), which
also gave the idea for matching the car to a road. Its license is below.

The maps are not in this repository. They are downloaded to the device, and are
© [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, under the Open Database License.

## mapd

Copyright © 2025 Jacob Pfeifer

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

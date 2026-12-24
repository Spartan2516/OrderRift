# Software in this directory

These files let the OrderRift website run Python in your browser. They are unmodified copies.

| Files | Project | License |
| --- | --- | --- |
| `pyodide.mjs`, `pyodide.asm.mjs`, `pyodide.asm.wasm` | [Pyodide](https://github.com/pyodide/pyodide) | [MPL 2.0](https://www.mozilla.org/MPL/2.0/) |
| `python_stdlib.zip`, and the interpreter inside `pyodide.asm.wasm` | [CPython](https://github.com/python/cpython), Copyright (c) Python Software Foundation. All rights reserved. | [PSF License Version 2](https://docs.python.org/3/license.html) |
| `*.whl` | Pydantic and its dependencies | In the `dist-info` directory inside each file |

The source code of Pyodide, including its patches to CPython and the libraries it links, is at the
address above, under the tag that matches this directory's version number.

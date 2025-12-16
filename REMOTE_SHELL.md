### Core Objects

| Object | Description |
|--------|-------------|
| `bn` | The `binaryninja` module |
| `bv` | Current BinaryView from GUI (use `refresh()` to update) |

### Navigation

| Function | Description |
|----------|-------------|
| `here()` | Get current cursor address from GUI |
| `cf()` | Get function at cursor (alias: `current_function()`) |
| `refresh()` | Update `bv` to current GUI tab |

### Binary Management

| Function | Description |
|----------|-------------|
| `load(path)` | Load binary server-side |
| `bvs()` | List all open binaries |
| `get(idx)` | Get BinaryView by index |

### Code Execution

| Function | Description |
|----------|-------------|
| `ex(code, return_var=None)` | Execute Python code server-side |
| `ev(expr)` | Evaluate expression server-side |
| `reset()` | Reset server-side namespace |

### WARP Signatures

| Function | Description |
|----------|-------------|
| `warp_import(file)` | Import a .warp file |
| `warp_import_dir(dir)` | Import all .warp files from directory |
| `warp_export(output)` | Export signatures to .warp file |
| `warp_export_dir(dir)` | Bulk export from directory of binaries |
| `warp_match()` | Run WARP matcher on current view |
| `warp_list()` | List all WARP containers and sources |

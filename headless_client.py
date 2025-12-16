#!/bin/ipython

# improved headless client

import rpyc
from rpyc.utils.classic import obtain
from IPython import embed

c = rpyc.connect("localhost", 18812, config={
    "allow_public_attrs": True,
    "allow_all_attrs": True,
    "allow_pickle": True,
    "sync_request_timeout": None,
})

bn = c.root.binaryninja
bv = c.root.bv  

def load(path, update_analysis=True):
    # server side exec load binary (or its slow)
    code = f'''
import binaryninja
import sys
server = sys.modules.get('binja-headless.server', None)
if server and not hasattr(server, 'g_loaded_bvs'):
    server.g_loaded_bvs = []
loaded_bv = binaryninja.load("{path}")
if loaded_bv:
    if {update_analysis}:
        loaded_bv.update_analysis_and_wait()
    if server:
        server.g_loaded_bvs.append(loaded_bv)
'''
    return c.root.exec(code, 'loaded_bv')

def ex(code, return_var=None):
    # i hate rpcs
    wrapper = f'''
import sys
import binaryninja
server = sys.modules.get('binja-headless.server', None)
if server and not hasattr(server, '_client_ns'):
    server._client_ns = {{'binaryninja': binaryninja}}
ns = server._client_ns if server else {{}}
ns['binaryninja'] = binaryninja
# Get current bv
try:
    from binaryninjaui import UIContext
    ctx = UIContext.activeContext()
    if ctx:
        vf = ctx.getCurrentViewFrame()
        if vf:
            ns['bv'] = vf.getCurrentBinaryView()
except:
    pass
exec("""{code.replace('"', '\\"')}""", ns)
_ex_result = ns.get('{return_var}') if '{return_var}' != 'None' else None
'''
    return c.root.exec(wrapper, '_ex_result')

def ev(expr):
    #eval as in server side
    wrapper = f'''
import sys
import binaryninja
server = sys.modules.get('binja-headless.server', None)
if server and not hasattr(server, '_client_ns'):
    server._client_ns = {{'binaryninja': binaryninja}}
ns = server._client_ns if server else {{}}
_ev_result = eval("""{expr.replace('"', '\\"')}""", ns)
'''
    return c.root.exec(wrapper, '_ev_result')

def refresh():
    # refresh tab
    global bv
    bv = c.root.bv
    return bv

def bvs():
    # binary views
    code = '''
import sys
server = sys.modules.get('binja-headless.server', None)
g_loaded_bvs = getattr(server, 'g_loaded_bvs', []) if server else []
result = []
try:
    from binaryninjaui import UIContext
    seen = set()
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            bv = vf.getCurrentBinaryView()
            if bv and bv.file.filename not in seen:
                seen.add(bv.file.filename)
                result.append((len(result), bv.file.filename))
except:
    pass
for bv in g_loaded_bvs:
    try:
        fn = bv.file.filename
        if fn and fn not in [r[1] for r in result]:
            result.append((len(result), fn))
    except:
        pass
'''
    # Use exec's return_var feature
    result = c.root.exec(code, 'result')
    if result:
        for item in result:
            idx, path = int(item[0]), str(item[1])
            print(f"  [{idx}] {path}")
    else:
        print("  (no binaries found)")

def get(idx):
     # exec bin view index
    code = f'''
import sys
server = sys.modules.get('binja-headless.server', None)
g_loaded_bvs = getattr(server, 'g_loaded_bvs', []) if server else []
all_bvs = []
try:
    from binaryninjaui import UIContext
    seen = set()
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            bv = vf.getCurrentBinaryView()
            if bv and id(bv) not in seen:
                seen.add(id(bv))
                all_bvs.append(bv)
except:
    pass
for bv in g_loaded_bvs:
    if id(bv) not in {{id(b) for b in all_bvs}}:
        all_bvs.append(bv)
get_result = all_bvs[{idx}] if 0 <= {idx} < len(all_bvs) else None
'''
    return c.root.exec(code, 'get_result')

def reset():
    c.root.reset_ns()

def here():
    # like console
    code = '''
here_result = None
try:
    from binaryninjaui import UIContext
    # activeContext() returns None from rpyc thread, use allContexts()
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            here_result = vf.getCurrentOffset()
            break
except:
    pass
'''
    return c.root.exec(code, 'here_result')

def current_function():
    addr = here()
    if addr is None:
        return None
    # use fresh bv from GUI
    code = f'''
cf_result = None
try:
    from binaryninjaui import UIContext
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            bv = vf.getCurrentBinaryView()
            if bv:
                # Try get_function_at first, then get_functions_containing
                cf_result = bv.get_function_at({addr})
                if not cf_result:
                    funcs = bv.get_functions_containing({addr})
                    cf_result = funcs[0] if funcs else None
            break
except:
    pass
'''
    return c.root.exec(code, 'cf_result')

# alias for convenience
cf = current_function

# WARP signature functions
def warp_match(view=None):
    code = '''
warp_result = {"matched": 0, "errors": []}
try:
    from binaryninja.warp import run_matcher
    from binaryninjaui import UIContext

    target_bv = None
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            target_bv = vf.getCurrentBinaryView()
            break

    if target_bv:
        run_matcher(target_bv)
        warp_result["matched"] = True
        warp_result["view"] = target_bv.file.filename
    else:
        warp_result["errors"].append("No BinaryView found")
except Exception as e:
    warp_result["errors"].append(str(e))
'''
    result = c.root.exec(code, 'warp_result')
    if result.get("matched"):
        print(f"WARP matcher completed on: {result.get('view')}")
    else:
        print(f"WARP match failed: {result.get('errors')}")
    return result

def warp_import(warp_file, apply_to_bv=True):
    """Import a .warp file and optionally apply to current view.

    Args:
        warp_file: Path to .warp file
        apply_to_bv: If True, run matcher after importing
    """
    import os
    warp_file = os.path.expanduser(warp_file)

    code = f'''
import os
warp_import_result = {{"success": False, "matched": 0, "errors": []}}
try:
    from binaryninja.warp import WarpContainer, WarpTarget, run_matcher
    from binaryninjaui import UIContext

    warp_path = "{warp_file}"

    # Get "User" container to add the source
    container = WarpContainer.by_name("User")
    if not container:
        warp_import_result["errors"].append("Could not get User container")
    else:
        # Check if source already exists
        existing = [str(s) for s in container.sources]
        if warp_path in existing:
            warp_import_result["already_loaded"] = True
            warp_import_result["success"] = True
        else:
            # Add the .warp file as a source
            source = container.add_source(warp_path)
            if source:
                warp_import_result["success"] = True
                warp_import_result["source"] = warp_path
            else:
                warp_import_result["errors"].append("Failed to add source")

        # Apply to current view if requested
        if {apply_to_bv} and warp_import_result["success"]:
            target_bv = None
            for ctx in UIContext.allContexts():
                vf = ctx.getCurrentViewFrame()
                if vf:
                    target_bv = vf.getCurrentBinaryView()
                    break
            if target_bv:
                run_matcher(target_bv)
                warp_import_result["applied_to"] = target_bv.file.filename

except Exception as e:
    warp_import_result["errors"].append(str(e))
'''
    result = c.root.exec(code, 'warp_import_result')

    if result.get("success"):
        if result.get("already_loaded"):
            print(f"WARP source already loaded: {warp_file}")
        else:
            print(f"WARP source added: {warp_file}")
        if result.get("applied_to"):
            print(f"Matcher applied to: {result.get('applied_to')}")
    else:
        print(f"WARP import failed: {result.get('errors')}")
    return result

def warp_list():
    """List all WARP containers and their sources."""
    code = '''
warp_list_result = []
try:
    from binaryninja.warp import WarpContainer
    for container in WarpContainer.all():
        sources = []
        for s in container.sources:
            # Try to get the actual path
            path = container.get_source_path(s)
            sources.append(path if path else str(s))
        warp_list_result.append({
            "name": container.name,
            "sources": sources,
            "count": len(sources)
        })
except Exception as e:
    warp_list_result = [{"error": str(e)}]
'''
    result = c.root.exec(code, 'warp_list_result')
    for container in result:
        if "error" in container:
            print(f"Error: {container['error']}")
        else:
            print(f"{container['name']} ({container['count']} sources):")
            for src in container['sources'][:10]:  # Show first 10
                print(f"  {src}")
            if container['count'] > 10:
                print(f"  ... and {container['count'] - 10} more")
    return result

def warp_import_dir(directory, pattern="*.warp", apply_to_bv=True):
    """Import all .warp files from a directory.

    Args:
        directory: Path to directory containing .warp files
        pattern: Glob pattern (default: "*.warp")
        apply_to_bv: If True, run matcher after importing all files
    """
    import os
    import glob
    directory = os.path.expanduser(directory)
    warp_files = glob.glob(os.path.join(directory, pattern))

    if not warp_files:
        print(f"No {pattern} files found in {directory}")
        return []

    print(f"Found {len(warp_files)} .warp files in {directory}")
    results = []

    for warp_file in warp_files:
        code = f'''
import os
warp_dir_result = {{"success": False, "file": "{warp_file}", "errors": []}}
try:
    from binaryninja.warp import WarpContainer
    container = WarpContainer.by_name("User")
    if container:
        existing = [container.get_source_path(s) for s in container.sources]
        if "{warp_file}" in existing:
            warp_dir_result["already_loaded"] = True
            warp_dir_result["success"] = True
        else:
            source = container.add_source("{warp_file}")
            if source:
                warp_dir_result["success"] = True
            else:
                warp_dir_result["errors"].append("Failed to add source")
except Exception as e:
    warp_dir_result["errors"].append(str(e))
'''
        result = c.root.exec(code, 'warp_dir_result')
        results.append(result)
        if result.get("success"):
            status = "already loaded" if result.get("already_loaded") else "added"
            print(f"  [{status}] {os.path.basename(warp_file)}")
        else:
            print(f"  [FAILED] {os.path.basename(warp_file)}: {result.get('errors')}")

    # Run matcher once at the end
    if apply_to_bv:
        print("Running WARP matcher...")
        warp_match()

    return results

def warp_export(output_path, view=None, only_named=True):
    """Export functions from current view to a .warp file.

    Args:
        output_path: Path for output .warp file
        view: BinaryView to export (default: current GUI view)
        only_named: If True, skip auto-generated names (sub_, j_, etc.)
    """
    import os
    output_path = os.path.expanduser(output_path)

    code = f'''
import os
warp_export_result = {{"success": False, "functions": 0, "errors": []}}
try:
    from binaryninja.warp import WarpContainer, WarpTarget, WarpFunction
    from binaryninjaui import UIContext

    # Get target BinaryView
    target_bv = None
    for ctx in UIContext.allContexts():
        vf = ctx.getCurrentViewFrame()
        if vf:
            target_bv = vf.getCurrentBinaryView()
            break

    if not target_bv:
        warp_export_result["errors"].append("No BinaryView found")
    else:
        container = WarpContainer.by_name("User")
        if not container:
            warp_export_result["errors"].append("Could not get User container")
        else:
            output_file = "{output_path}"

            # Remove existing file if present
            if os.path.exists(output_file):
                os.unlink(output_file)

            source = container.add_source(output_file)
            if not source:
                warp_export_result["errors"].append("Failed to create source")
            else:
                target = WarpTarget(target_bv.platform)

                # Filter functions
                def should_include(func):
                    if not {only_named}:
                        return True
                    sym = getattr(func, "symbol", None)
                    if not sym:
                        return False
                    name = getattr(sym, "name", "") or ""
                    if not name:
                        return False
                    if name.startswith(("sub_", "j_", "thunk_", "nullsub_", "unknown")):
                        return False
                    if getattr(sym, "auto_defined", False):
                        return False
                    return True

                funcs = [f for f in target_bv.functions if should_include(f)]
                warp_funcs = [WarpFunction(f) for f in funcs]

                container.add_functions(target, source, warp_funcs)
                container.commit_source(source)

                warp_export_result["success"] = True
                warp_export_result["functions"] = len(funcs)
                warp_export_result["output"] = output_file
                warp_export_result["view"] = target_bv.file.filename

except Exception as e:
    warp_export_result["errors"].append(str(e))
'''
    result = c.root.exec(code, 'warp_export_result')

    if result.get("success"):
        print(f"Exported {result.get('functions')} functions to: {result.get('output')}")
        print(f"  From: {result.get('view')}")
    else:
        print(f"WARP export failed: {result.get('errors')}")
    return result

def warp_export_dir(input_dir, output_dir=None, pattern="*", only_named=True, skip_existing=True):
    """Export WARP signatures from all binaries in a directory.

    Args:
        input_dir: Directory containing binaries to export
        output_dir: Output directory for .warp files (default: same as input_dir)
        pattern: Glob pattern to filter binaries (default: "*")
        only_named: If True, skip auto-generated names (sub_, j_, etc.)
        skip_existing: If True, skip binaries that already have .warp files

    Returns:
        List of export results
    """
    import os
    import glob
    input_dir = os.path.expanduser(input_dir)
    output_dir = os.path.expanduser(output_dir) if output_dir else input_dir

    if not os.path.isdir(input_dir):
        print(f"Error: {input_dir} is not a directory")
        return []

    os.makedirs(output_dir, exist_ok=True)

    # Find all files matching pattern
    all_files = glob.glob(os.path.join(input_dir, pattern))
    # Filter out directories and .warp files
    binaries = [f for f in all_files if os.path.isfile(f) and not f.endswith('.warp')]

    if not binaries:
        print(f"No binaries found matching '{pattern}' in {input_dir}")
        return []

    print(f"Found {len(binaries)} binaries in {input_dir}")
    results = []

    for binary_path in binaries:
        basename = os.path.basename(binary_path)
        warp_path = os.path.join(output_dir, basename + ".warp")

        # Skip if .warp already exists
        if skip_existing and os.path.exists(warp_path):
            print(f"  [SKIP] {basename} (already exists)")
            results.append({"file": binary_path, "skipped": True})
            continue

        print(f"  [LOAD] {basename}...", end=" ", flush=True)

        # Load and export using server-side exec
        code = f'''
import os
warp_bulk_result = {{"success": False, "functions": 0, "errors": [], "file": "{binary_path}"}}
try:
    import binaryninja
    from binaryninja.warp import WarpContainer, WarpTarget, WarpFunction

    # Load binary
    loaded_bv = binaryninja.load("{binary_path}")
    if not loaded_bv:
        warp_bulk_result["errors"].append("Failed to load binary")
    else:
        loaded_bv.update_analysis_and_wait()

        container = WarpContainer.by_name("User")
        if not container:
            warp_bulk_result["errors"].append("Could not get User container")
        else:
            output_file = "{warp_path}"

            # Remove existing file if present
            if os.path.exists(output_file):
                os.unlink(output_file)

            source = container.add_source(output_file)
            if not source:
                warp_bulk_result["errors"].append("Failed to create source")
            else:
                target = WarpTarget(loaded_bv.platform)

                # Filter functions
                def should_include(func):
                    if not {only_named}:
                        return True
                    sym = getattr(func, "symbol", None)
                    if not sym:
                        return False
                    name = getattr(sym, "name", "") or ""
                    if not name:
                        return False
                    if name.startswith(("sub_", "j_", "thunk_", "nullsub_", "unknown")):
                        return False
                    if getattr(sym, "auto_defined", False):
                        return False
                    return True

                funcs = [f for f in loaded_bv.functions if should_include(f)]
                warp_funcs = [WarpFunction(f) for f in funcs]

                container.add_functions(target, source, warp_funcs)
                container.commit_source(source)

                warp_bulk_result["success"] = True
                warp_bulk_result["functions"] = len(funcs)
                warp_bulk_result["output"] = output_file

        # Close the binary view
        if loaded_bv:
            loaded_bv.file.close()

except Exception as e:
    warp_bulk_result["errors"].append(str(e))
'''
        result = c.root.exec(code, 'warp_bulk_result')
        results.append(result)

        if result.get("success"):
            print(f"{result.get('functions')} functions exported")
        else:
            print(f"FAILED: {result.get('errors')}")

    success = sum(1 for r in results if r.get("success"))
    skipped = sum(1 for r in results if r.get("skipped"))
    failed = len(results) - success - skipped
    print(f"\nsummary: {success} exported, {skipped} skipped, {failed} failed")

    return results

print("connected to Binary Ninja rpyc server")
print("  bn              = binaryninja module")
print("  bv              = current BinaryView (from GUI)")
print("  here()          = current cursor address")
print("  cf()            = function at cursor")
print("  refresh()       = update bv to current GUI tab")
print("  load(path)      = load binary server-side")
print("  ex(code)        = exec code server-side")
print("  ev(expr)        = eval expr server-side")
print("  bvs()           = list all open binaries")
print("  get(i)          = get BinaryView by index")
print("  warp_import(f)  = import .warp file")
print("  warp_import_dir = import all .warp from dir")
print("  warp_export(f)  = export sigs to .warp file")
print("  warp_export_dir = bulk export from dir of binaries")
print("  warp_match()    = run WARP matcher")
print("  warp_list()     = list WARP sources")

embed()

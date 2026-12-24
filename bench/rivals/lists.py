import sys, json

sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
from mcpc import Mcp
import os

C0 = os.environ.get('COMP', '/opt/comp')
C = {
    'ours 80999d7': ([C0 + '/ours/80999d7', 'serve', '--workspace', '/tmp/w1'], {}),
    'ours c341b40': ([C0 + '/ours/c341b40', 'serve', '--workspace', '/tmp/w2'], {}),
    'ours c341b40 --compact': ([C0 + '/ours/c341b40', 'serve', '--workspace', '/tmp/w3', '--compact'], {}),
    'EL4CTEO': ([C0 + '/el4cteo/target/release/rust-blender-mcp'], {}),
    'melihbozkurt10': (
        [C0 + '/melihbozkurt10/target/release/blender-mcp'],
        {'BLENDER_MCP_PORT': '9911', 'BLENDER_MCP_WORKSPACE': '/tmp/w4'},
    ),
    'melihbozkurt10 all': (
        [C0 + '/melihbozkurt10/target/release/blender-mcp'],
        {'BLENDER_MCP_PORT': '9912', 'BLENDER_MCP_WORKSPACE': '/tmp/w4', 'BLENDER_MCP_EAGER_TOOLS': '1'},
    ),
    'djeada': ([C0 + '/djeada/.v/bin/python', '-m', 'blender_mcp_server'], {'PYTHONPATH': C0 + '/djeada/src:' + C0 + '/djeada'}),
    'djeada compact': (
        [C0 + '/djeada/.v/bin/python', '-m', 'blender_mcp_server', '--profile', 'compact'],
        {'PYTHONPATH': C0 + '/djeada/src:' + C0 + '/djeada'},
    ),
    'frugal': (
        [C0 + '/mohakmalviya/.v/bin/python', '-c', 'from compact_mcp.server import main;main()'],
        {'PYTHONPATH': C0 + '/mohakmalviya/src'},
    ),
    'ahujasid': (
        [C0 + '/ahujasid/.v/bin/python', '-c', 'from blender_mcp.server import main;main()'],
        {
            'PYTHONPATH': C0 + '/ahujasid/src',
            'DISABLE_TELEMETRY': 'true',
            'BLENDER_MCP_DISABLE_TELEMETRY': 'true',
            'BLENDERMCP_NO_UPDATE_CHECK': '1',
        },
    ),
}
import os

for w in '1234':
    os.makedirs('/tmp/w' + w, exist_ok=True)
out = {}
full = {}
for k, (c, e) in C.items():
    try:
        m = Mcp(c, e, log='/tmp/lists.log')
        t = m.tools()
        b = len(
            json.dumps(
                [{q: x.get(q) for q in ('name', 'description', 'inputSchema')} for x in t], separators=(',', ':'), ensure_ascii=False
            ).encode()
        )
        out[k] = dict(tools=len(t), definition_bytes=b, instruction_bytes=len((m.init.get('instructions') or '').encode()))
        full[k] = t
        m.close()
    except Exception as x:
        out[k] = dict(error=str(x)[:200])
    print(k, out[k])
json.dump(out, open('/tmp/lists.json', 'w'), indent=1)
json.dump(full, open('/tmp/schemas.json', 'w'))

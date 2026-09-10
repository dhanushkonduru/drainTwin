// Parse the map template's script so a broken edit cannot ship.
// Run: node tests/test_map_template.js
const fs = require('fs'), path = require('path'), vm = require('vm');

const file = path.join(__dirname, '..', 'viewer', 'map_template.html');
const html = fs.readFileSync(file, 'utf8');

const open = html.indexOf('<script>\nconst D =');
if (open < 0) { console.error('FAIL: could not find the template script'); process.exit(1); }
const body = html.slice(html.indexOf('\n', open) + 1, html.lastIndexOf('</script>'));

// The placeholder is not valid JS on its own; stand in a minimal payload.
const src = body.replace('__PAYLOAD__', JSON.stringify({
  site: 'X', grid: 'EPSG:1', bounds: [[0, 0], [1, 1]],
  network: { type: 'FeatureCollection', features: [] }, sensors: [],
  answer: null, summary: { sensors: 0 },
}));

try {
  new vm.Script(src, { filename: 'map_template.html' });
  console.log('ok  the template script parses');
} catch (e) {
  console.error('FAIL: ' + e.message);
  process.exit(1);
}

for (const needed of ['focusAnswer', 'COLOR', 'legend', 'What is wrong', 'Blue dot']) {
  if (!src.includes(needed)) {
    console.error(`FAIL: template no longer mentions ${needed}`);
    process.exit(1);
  }
}
console.log('ok  the panel still explains itself');

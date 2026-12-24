// Runs the Khronos glTF Asset Auditor on one GLB and prints its report as JSON.
//   node audit.mjs SCHEMA.json MODEL.glb [PRODUCT.json]
import { Auditor } from '@khronosgroup/gltf-asset-auditor';

const [schema, model, product] = process.argv.slice(2);
const auditor = new Auditor();
auditor.decimalDisplayPrecision = 4;
await auditor.schema.loadFromFileSystem(schema);
await auditor.model.loadFromFileSystem([model]);
if (product) await auditor.productInfo.loadFromFileSystem(product);
auditor.generateReport();
const checks = auditor.report.getItems().map(({ name, tested, pass, message }) => ({ name, tested, pass, message }));
console.log(JSON.stringify({ version: auditor.version, checks }));
process.exit(0); // Babylon.js keeps timers running

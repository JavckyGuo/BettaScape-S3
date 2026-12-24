#!/usr/bin/env node
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const zlib = require("node:zlib");
const ROOT = path.resolve(__dirname, "..");
const DIST = path.join(ROOT, "dist");
const TEMPLATE = path.join(ROOT, "web", "flasher-template.html");
const BUNDLE = path.join(ROOT, "web", "vendor", "esptool-js.bundle.mjs");
const EXPECTED_BUNDLE_SHA256 = "ac4fab0d5613f4ee784f62b666c03d3d94572d5aa9f8c52ac6fb704208a2c911";
const EXPECTED = [[0x0000, "bootloader.bin"], [0x8000, "partitions.bin"], [0xE000, "boot_app0.bin"], [0x10000, "firmware.bin"], [0x310000, "bettascape.bin"]];
function need(ok, message) { if (!ok) throw new Error(message); }
function sha256(bytes) { return crypto.createHash("sha256").update(bytes).digest("hex"); }
function chunks(bytes) { const text = bytes.toString("base64"), out = []; for (let i = 0; i < text.length; i += 32768) out.push(text.slice(i, i + 32768)); return out; }
function gzipBase64(bytes) { return chunks(zlib.gzipSync(bytes, { level: 9, mtime: 0 })); }
function verifyPayload(payload, manifest, bundleHash) {
  need(payload.manifest.version === manifest.version && payload.manifest.sku === 33867, "内嵌版本或 SKU 不一致");
  need(payload.esptoolJsSha256 === bundleHash, "内嵌烧录库哈希不一致");
  for (const [address, name] of EXPECTED) {
    const meta = manifest.images[name];
    need(meta && meta.offset === address, name + " 地址不一致");
    const bytes = zlib.gunzipSync(Buffer.from(payload.images[name].join(""), "base64"));
    need(bytes.length === meta.bytes && sha256(bytes) === meta.sha256, name + " 内嵌资源校验失败");
  }
}
function main() {
  const manifest = JSON.parse(fs.readFileSync(path.join(DIST, "manifest.json"), "utf8"));
  need(/^\d+\.\d+\.\d+$/.test(manifest.version), "manifest 版本号格式错误");
  need(manifest.sku === 33867, "目标 SKU 必须为 33867");
  const bundle = fs.readFileSync(BUNDLE), bundleHash = sha256(bundle);
  need(bundleHash === EXPECTED_BUNDLE_SHA256, "esptool-js bundle 哈希变化，请审核依赖后更新固定哈希");
  need(bundle.includes(Buffer.from("export{")) && bundle.includes(Buffer.from("ESPLoader")) && bundle.includes(Buffer.from("Transport")), "烧录库接口不完整");
  const images = {}; let totalBytes = 0;
  for (const [address, name] of EXPECTED) {
    const meta = manifest.images[name], bytes = fs.readFileSync(path.join(DIST, name));
    need(meta && meta.offset === address && meta.bytes === bytes.length, name + " 与 manifest 地址或长度不符");
    need(sha256(bytes) === meta.sha256, name + " SHA-256 不符");
    images[name] = gzipBase64(bytes); totalBytes += bytes.length;
  }
  const payload = { manifest, totalBytes, esptoolJsSha256: bundleHash, esptoolJs: gzipBase64(bundle), images };
  const template = fs.readFileSync(TEMPLATE, "utf8").replace(/\r\n/g, "\n");
  const marker = "@@INLINE_ASSETS_JSON@@", versionMarker = "@@RELEASE_VERSION@@";
  need(template.includes(marker) && template.includes(versionMarker), "模板占位符缺失");
  need(template.includes("loader.IS_STUB !== true") && /\beraseAll:\s*true\b/.test(template), "烧录页必须检查 RAM stub 并执行全片擦除");
  const html = template.replace(marker, JSON.stringify(payload)).replaceAll(versionMarker, manifest.version);
  need(!html.includes(marker) && !html.includes(versionMarker), "资源占位符未完全替换");
  const speciesId = manifest.species && manifest.species.id;
  need(typeof speciesId === "string" && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(speciesId), "manifest 缺少有效鱼种 id");
  const name = "BettaScape-S3-33867-" + speciesId + "-v" + manifest.version + "-WebFlasher.html";
  const output = path.join(DIST, name); fs.writeFileSync(output, html, "utf8");
  const emitted = fs.readFileSync(output, "utf8"), startMarker = "const PACK = ", endMarker = ";\n\nconst EXPECTED_FILES";
  const start = emitted.indexOf(startMarker), end = emitted.indexOf(endMarker, start);
  need(start >= 0 && end > start, "无法读取输出网页资源清单");
  verifyPayload(JSON.parse(emitted.slice(start + startMarker.length, end)), manifest, bundleHash);
  console.log("Generated " + path.relative(ROOT, output));
  console.log("Verified 5 images, " + totalBytes.toLocaleString("en-US") + " firmware/resource bytes, SHA-256 " + bundleHash);
  console.log("HTML size " + fs.statSync(output).size.toLocaleString("en-US") + " bytes");
}
main();

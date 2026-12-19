#!/bin/sh
set -eu
web_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
output=${1:?Provide an output directory}
config=${2:-"$web_dir/config.json"}
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
curl -fsSL --max-time 30 https://registry.npmjs.org/@auth0/auth0-spa-js/-/auth0-spa-js-2.11.0.tgz -o "$scratch/sdk.tgz"
echo "190eed695dfe051d5393b36efe1dc275a720f55f9c88d98069b9969eb48cb088  $scratch/sdk.tgz" | shasum -a 256 -c -
tar -xzf "$scratch/sdk.tgz" -C "$scratch" package/LICENSE package/dist/auth0-spa-js.production.js package/dist/auth0-spa-js.worker.production.js
mkdir "$output"
cp "$web_dir"/index.html "$web_dir"/style.css "$web_dir"/app.mjs "$web_dir"/client.mjs "$web_dir"/auth.mjs "$web_dir"/start.mjs "$output/"
cp "$web_dir/quant-workspace.mjs" "$output/"
cp "$web_dir/../python-research/dashboard.html" "$web_dir/../python-research/quantitative.css" "$web_dir/../python-research/quantitative.mjs" "$output/"
cp "$config" "$output/config.json"
cp "$scratch/package/LICENSE" "$output/auth0.LICENSE"
cp "$scratch/package/dist/auth0-spa-js.production.js" "$output/auth0.js"
cp "$scratch/package/dist/auth0-spa-js.worker.production.js" "$output/auth0.worker.js"

"""HTML for comparing two local screenshots in an offline report."""


def render_comparison_picker() -> str:
    """Build a local-image picker with an annotated diff preview and download."""
    return """<section class="compare-picker" aria-labelledby="compare-heading">
  <h2 id="compare-heading">选择两张截图生成差异图</h2>
  <p>选择本机保存的前后截图。图片只在当前浏览器中处理，不会上传。</p>
  <div class="compare-picker-grid">
    <label>前一次截图<input id="compare-before-file" data-testid="compare-before-file" type="file" accept="image/png"></label>
    <label>后一次截图<input id="compare-after-file" data-testid="compare-after-file" type="file" accept="image/png"></label>
  </div>
  <button id="compare-generate" data-testid="compare-generate" type="button" disabled>生成差异图</button>
  <span id="compare-status" class="compare-status" role="status">请选择两张图片。</span>
  <div id="compare-result" class="compare-result" hidden>
    <strong id="compare-metrics"></strong>
    <canvas id="compare-diff" data-testid="compare-diff" aria-label="所选截图的差异图"></canvas>
    <a id="compare-download" class="compare-download" data-testid="compare-download" download="截图差异图.png">下载差异图 PNG</a>
  </div>
</section>
<style>
  .compare-picker { margin: 22px 0; padding: 18px; background: #fff; border: 1px solid #dce1e6; border-radius: 10px; }
  .compare-picker h2 { margin: 0 0 5px; font-size: 20px; }
  .compare-picker p { margin: 0 0 14px; color: #56616b; }
  .compare-picker-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .compare-picker label { display: grid; gap: 6px; font-weight: 650; }
  .compare-picker input[type=file] { width: 100%; padding: 8px; border: 1px solid #c7d0da; border-radius: 7px; background: #f9fafb; font: inherit; }
  .compare-picker button, .compare-download { display: inline-block; margin-top: 14px; padding: 8px 14px; border: 1px solid #176b43; border-radius: 7px; color: #fff; background: #17834f; font: inherit; font-weight: 650; cursor: pointer; text-decoration: none; }
  .compare-picker button:disabled { opacity: .5; cursor: default; }
  .compare-status { display: inline-block; margin-left: 9px; color: #56616b; }
  .compare-result { margin-top: 18px; }
  .compare-result[hidden] { display: none; }
  #compare-diff { display: block; max-width: 100%; height: auto; margin-top: 8px; border: 1px solid #dce1e6; background: white; }
  .compare-download { margin-top: 8px; color: #176b43; border-color: #b8d8c8; background: #edf8f1; font-size: 14px; }
  @media (max-width: 700px) { .compare-picker-grid { grid-template-columns: 1fr; } }
</style>
<script>
(() => {
  const beforeInput = document.querySelector('#compare-before-file');
  const afterInput = document.querySelector('#compare-after-file');
  const generate = document.querySelector('#compare-generate');
  const status = document.querySelector('#compare-status');
  const result = document.querySelector('#compare-result');
  const metrics = document.querySelector('#compare-metrics');
  const canvas = document.querySelector('#compare-diff');
  const download = document.querySelector('#compare-download');
  const files = { before: null, after: null };
  let downloadUrl = null;

  function updateSelection() {
    files.before = beforeInput.files[0] || null;
    files.after = afterInput.files[0] || null;
    generate.disabled = !files.before || !files.after;
    result.hidden = true;
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    downloadUrl = null;
    download.removeAttribute('href');
    status.textContent = generate.disabled
      ? '请选择两张图片。'
      : '已选择两张图片，可以生成差异图。';
  }

  function loadImage(file) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      const url = URL.createObjectURL(file);
      image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
      image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('图片无法读取。')); };
      image.src = url;
    });
  }

  function getPixels(image, width, height) {
    const layer = document.createElement('canvas');
    layer.width = width;
    layer.height = height;
    const context = layer.getContext('2d');
    context.fillStyle = '#fff';
    context.fillRect(0, 0, width, height);
    context.drawImage(image, 0, 0);
    return context.getImageData(0, 0, width, height).data;
  }

  async function renderDiff(before, after) {
    const width = Math.max(before.naturalWidth, after.naturalWidth);
    const height = Math.max(before.naturalHeight, after.naturalHeight);
    const first = getPixels(before, width, height);
    const second = getPixels(after, width, height);
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    const output = context.createImageData(width, height);
    let changed = 0;

    for (let index = 0; index < output.data.length; index += 4) {
      const pixelIndex = index / 4;
      const x = pixelIndex % width;
      const y = Math.floor(pixelIndex / width);
      const beforeCoversPixel = x < before.naturalWidth && y < before.naturalHeight;
      const afterCoversPixel = x < after.naturalWidth && y < after.naturalHeight;
      const equal = beforeCoversPixel === afterCoversPixel
        && first[index] === second[index]
        && first[index + 1] === second[index + 1]
        && first[index + 2] === second[index + 2]
        && first[index + 3] === second[index + 3];
      if (equal) {
        const gray = Math.round((first[index] * 299
          + first[index + 1] * 587
          + first[index + 2] * 114) / 1000);
        output.data[index] = gray;
        output.data[index + 1] = gray;
        output.data[index + 2] = gray;
      } else {
        output.data[index] = 255;
        output.data[index + 1] = 0;
        output.data[index + 2] = 0;
        changed += 1;
      }
      output.data[index + 3] = 255;
    }

    context.putImageData(output, 0, 0);
    const total = width * height;
    metrics.textContent = `图片尺寸 ${width} × ${height}，标出 ${changed.toLocaleString()} 个变化像素（${total ? (changed * 100 / total).toFixed(2) : '0.00'}%）。`;
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (!blob) throw new Error('无法生成差异图。');
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    downloadUrl = URL.createObjectURL(blob);
    download.href = downloadUrl;
    result.hidden = false;
  }

  beforeInput.addEventListener('change', updateSelection);
  afterInput.addEventListener('change', updateSelection);
  generate.addEventListener('click', async () => {
    if (!files.before || !files.after) return;
    generate.disabled = true;
    status.textContent = '正在生成差异图…';
    try {
      const [before, after] = await Promise.all([
        loadImage(files.before),
        loadImage(files.after),
      ]);
      await renderDiff(before, after);
      status.textContent = '差异图已生成，可以预览或下载。';
    } catch (error) {
      status.textContent = error.message || '图片处理失败。';
    } finally {
      generate.disabled = !files.before || !files.after;
    }
  });
})();
</script>"""

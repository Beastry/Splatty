const state = { items: [], pulled: null, opened: false };
let splatViewer = null;

const rackRow = document.querySelector("#spine-row");
const stage = document.querySelector("#stage");
const cabinet = document.querySelector("#cabinet");
const inspect = document.querySelector("#inspect");
const splatHost = document.querySelector("#splat-host");
const inspectStatus = document.querySelector("#inspect-status");

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function itemByFolder(folder) {
  return state.items.find((item) => item.folder === folder);
}

function render() {
  const cds = state.items.filter((item) => item.kind === "cd");
  const splats = state.items.filter((item) => item.kind === "splat");
  rackRow.innerHTML = cds.length
    ? cds.map((item) => `
        <button class="spine-btn ${state.pulled === item.folder ? "selected" : ""}" type="button"
          data-folder="${esc(item.folder)}"
          style="background-image:url('${item.faces.spine}')"
          aria-label="${esc(item.name)}，书脊"></button>`).join("")
    : `<p class="empty">架子是空的。把 captureMode 为 cd_faces 的文件夹放到采集目录里。</p>`;

  const pulled = state.pulled ? itemByFolder(state.pulled) : null;
  if (!pulled || pulled.kind !== "cd") {
    stage.hidden = true;
    stage.innerHTML = "";
  } else {
    stage.hidden = false;
    const disc = pulled.faces.disc
      ? `<div class="disc" style="background-image:url('${pulled.faces.disc}')"></div>`
      : `<p class="no-disc">没有碟面照片。这一面本来就是可选的。</p>`;
    stage.innerHTML = `
      <div class="jewel ${state.opened ? "open" : "closed"}" id="jewel">
        <div class="tray" ${state.opened ? "" : "aria-hidden=\"true\""}>
          <div class="back" style="background-image:url('${pulled.faces.back || ""}')"></div>
          ${disc}
        </div>
        <button class="cover" type="button" style="background-image:url('${pulled.faces.front || ""}')"
          aria-label="${state.opened ? "盒盖已打开" : "打开盒盖"}"></button>
      </div>
      <p class="stage-caption">${esc(pulled.name)} · ${state.opened ? "盒盖已打开，能看到封面、封底和碟面" : "已抽出。再点一次盒盖，打开它。"}</p>
      <button type="button" id="put-back">放回架子</button>`;
  }

  cabinet.innerHTML = splats.length
    ? splats.map((item) => `
        <button class="figure" type="button" data-folder="${esc(item.folder)}">
          <div class="plinth" style="--swatch:${swatch(item.category)};${item.cover ? `background-image:url('${item.cover}')` : ""}"></div>
          <strong>${esc(item.name)}</strong>
          <span>${esc(label(item.category))}</span>
        </button>`).join("")
    : `<p class="empty">柜子是空的。splat/v001/splat.ply 会出现在这里。</p>`;
}

function swatch(category) {
  if (category === "brick") return "#c0392b";
  if (category === "badge") return "#3d6b9a";
  if (category === "toy") return "#2f8f6b";
  return "#d4a017";
}

function label(category) {
  return {
    figure: "手办",
    brick: "积木",
    badge: "吧唧",
    toy: "玩具",
    cd: "光盘",
    other: "其他",
  }[category] || "藏品";
}

function onSpine(folder) {
  if (state.pulled !== folder) {
    state.pulled = folder;
    state.opened = false;
  } else if (!state.opened) {
    state.opened = true;
  } else {
    state.pulled = null;
    state.opened = false;
  }
  render();
}

rackRow.addEventListener("click", (event) => {
  const button = event.target.closest(".spine-btn");
  if (!button) return;
  onSpine(button.dataset.folder);
});

stage.addEventListener("click", (event) => {
  if (event.target.closest("#put-back")) {
    state.pulled = null;
    state.opened = false;
    render();
    return;
  }
  if (event.target.closest("#jewel") && !state.opened) {
    state.opened = true;
    render();
  }
});

cabinet.addEventListener("click", (event) => {
  const button = event.target.closest(".figure");
  if (!button) return;
  const item = itemByFolder(button.dataset.folder);
  if (item) openInspect(item);
});

document.querySelector("#inspect-close").addEventListener("click", closeInspect);
inspect.addEventListener("cancel", (event) => {
  event.preventDefault();
  closeInspect();
});

async function openInspect(item) {
  try { splatViewer?.stop(); } catch { /* already stopped */ }
  splatViewer = null;
  splatHost.replaceChildren();
  inspectStatus.textContent = `正在打开「${item.name}」…`;
  if (!inspect.open) inspect.showModal();
  try {
    const GaussianSplats3D = await import("@mkkellogg/gaussian-splats-3d");
    splatViewer = new GaussianSplats3D.Viewer({
      cameraUp: [0, 1, 0],
      initialCameraPosition: [0, 0.12, 1.15],
      initialCameraLookAt: [0, 0, 0],
      rootElement: splatHost,
      sharedMemoryForWorkers: false,
      gpuAcceleratedSort: false,
    });
    await splatViewer.addSplatScene(item.splat, {
      showLoadingUI: false,
      splatAlphaRemovalThreshold: 1,
    });
    splatViewer.start();
    inspectStatus.textContent = `${item.name} · 拖动旋转查看`;
  } catch (error) {
    inspectStatus.textContent = `高斯查看器没有加载（需要网络上的 three 与 gaussian-splats-3d）：${error.message}`;
  }
}

function closeInspect() {
  const viewer = splatViewer;
  splatViewer = null;
  // stop() tears the canvas down. dispose() races with that and throws removeChild.
  try { viewer?.stop(); } catch { /* already stopped */ }
  if (inspect.open) inspect.close();
}

const library = await fetch("/api/library").then((response) => {
  if (!response.ok) throw new Error(`library ${response.status}`);
  return response.json();
});
state.items = library.items || [];
render();

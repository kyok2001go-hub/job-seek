import { fetchJobArtifacts, openOutputFolderForJob } from "./api.js";
import { copyTextWithFallback, el, getOutputInfo, rowJobId, state } from "./state.js";

export function parseGreetingSections(text) {
  const raw = String(text || "").trim();
  if (!raw) return [];
  const lines = raw.split(/\r?\n/);
  const sections = [];
  let curTitle = "";
  let curLines = [];
  for (const line of lines) {
    const m = line.match(/^【(.+?)】\s*$/);
    if (m) {
      if (curTitle || curLines.length) {
        sections.push({
          title: curTitle || "打招呼话术",
          body: curLines.join("\n").trim(),
        });
      }
      curTitle = m[1].trim();
      curLines = [];
    } else {
      curLines.push(line);
    }
  }
  if (curTitle || curLines.length) {
    sections.push({
      title: curTitle || "打招呼话术",
      body: curLines.join("\n").trim(),
    });
  }
  return sections.filter(s => s.body);
}

export function appendInlineFormatted(parent, text) {
  const raw = String(text || "");
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIdx = 0;
  let match;
  while ((match = pattern.exec(raw)) !== null) {
    if (match.index > lastIdx) {
      parent.appendChild(document.createTextNode(raw.slice(lastIdx, match.index)));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
      const strong = document.createElement("strong");
      strong.textContent = token.slice(2, -2);
      parent.appendChild(strong);
    } else if (token.startsWith("`") && token.endsWith("`") && token.length > 2) {
      const code = document.createElement("code");
      code.textContent = token.slice(1, -1);
      parent.appendChild(code);
    } else {
      parent.appendChild(document.createTextNode(token));
    }
    lastIdx = pattern.lastIndex;
  }
  if (lastIdx < raw.length) {
    parent.appendChild(document.createTextNode(raw.slice(lastIdx)));
  }
}

export function renderSafeMarkdown(container, mdText) {
  container.textContent = "";
  const wrap = document.createElement("div");
  wrap.className = "md-render";
  const lines = String(mdText || "").split(/\r?\n/);
  let i = 0;

  const isTableSeparator = line => /^\|?\s*:?-{2,}:?(?:\s*\|\s*:?-{2,}:?)*\s*\|?\s*$/.test(line.trim());
  const splitTableRow = line => {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map(cell => cell.trim());
  };

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i += 1;
      continue;
    }
    if (/^---+$/.test(trimmed)) {
      wrap.appendChild(document.createElement("hr"));
      i += 1;
      continue;
    }
    const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (hMatch) {
      const lvl = hMatch[1].length;
      const hEl = document.createElement(lvl === 1 ? "h1" : (lvl === 2 ? "h2" : "h3"));
      appendInlineFormatted(hEl, hMatch[2].trim());
      wrap.appendChild(hEl);
      i += 1;
      continue;
    }
    if (trimmed.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      const bq = document.createElement("blockquote");
      appendInlineFormatted(bq, quoteLines.join(" "));
      wrap.appendChild(bq);
      continue;
    }
    if (trimmed.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const tbl = document.createElement("table");
      const thead = document.createElement("thead");
      const hr = document.createElement("tr");
      for (const hText of headers) {
        const th = document.createElement("th");
        appendInlineFormatted(th, hText);
        hr.appendChild(th);
      }
      thead.appendChild(hr);
      tbl.appendChild(thead);
      const tbody = document.createElement("tbody");
      while (i < lines.length && lines[i].trim().includes("|") && !/^#{1,3}\s+/.test(lines[i].trim())) {
        const rowCells = splitTableRow(lines[i]);
        const tr = document.createElement("tr");
        for (let c = 0; c < headers.length; c++) {
          const td = document.createElement("td");
          appendInlineFormatted(td, rowCells[c] || "");
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
        i += 1;
      }
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      continue;
    }
    if (/^[-*]\s+/.test(trimmed)) {
      const ul = document.createElement("ul");
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineFormatted(li, lines[i].trim().replace(/^[-*]\s+/, ""));
        ul.appendChild(li);
        i += 1;
      }
      wrap.appendChild(ul);
      continue;
    }
    if (/^\d+\.\s+/.test(trimmed)) {
      const ol = document.createElement("ol");
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineFormatted(li, lines[i].trim().replace(/^\d+\.\s+/, ""));
        ol.appendChild(li);
        i += 1;
      }
      wrap.appendChild(ol);
      continue;
    }
    const p = document.createElement("p");
    appendInlineFormatted(p, trimmed);
    wrap.appendChild(p);
    i += 1;
  }
  container.appendChild(wrap);
}

export function renderArtifactToolbar(outInfo, copyText, copyLabel) {
  const bar = document.createElement("div");
  bar.className = "artifact-toolbar";
  const meta = document.createElement("span");
  meta.textContent = `当前版本：${outInfo.latest_dir_name}${outInfo.count > 1 ? `（共 ${outInfo.count} 份，已自动定位最新）` : ""}`;
  const actions = document.createElement("div");
  actions.className = "artifact-toolbar-actions";
  if (copyText) {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-sm";
    copyBtn.textContent = copyLabel || "复制全文";
    copyBtn.addEventListener("click", () => copyTextWithFallback(copyText, "已复制全部文本内容"));
    actions.appendChild(copyBtn);
  }
  const openBtn = document.createElement("button");
  openBtn.type = "button";
  openBtn.className = "btn btn-sm btn-primary";
  openBtn.textContent = "打开简历文件夹";
  openBtn.addEventListener("click", () => openOutputFolderForJob(outInfo.job_id || outInfo.prefix8));
  actions.appendChild(openBtn);
  bar.append(meta, actions);
  return bar;
}

export async function renderModalOutputTab(tabKey, row) {
  const targetIdx = state.activeModalIndex;
  const jobId = rowJobId(row);
  const outInfo = getOutputInfo(jobId);
  el.modalBody.textContent = "";
  if (!outInfo) {
    const empty = document.createElement("div");
    empty.className = "jd-missing";
    empty.textContent = "该岗位尚未生成定制简历产物。";
    el.modalBody.appendChild(empty);
    return;
  }
  if (state.importedMode && (!state.outputFolders || !state.outputFolders.exists)) {
    const warn = document.createElement("div");
    warn.className = "jd-missing";
    warn.textContent = "当前为纯本地导入模式，无法读取本地输出产物文件。请通过 job_viewer.py 启动本地服务查看。";
    el.modalBody.appendChild(warn);
    return;
  }

  const loading = document.createElement("div");
  loading.className = "sub-text";
  loading.textContent = "正在加载最新产物内容...";
  el.modalBody.appendChild(loading);

  let artifacts;
  try {
    artifacts = await fetchJobArtifacts(jobId);
  } catch (err) {
    if (state.activeModalIndex !== targetIdx || state.activeModalTab !== tabKey) return;
    el.modalBody.textContent = "";
    const errBox = document.createElement("div");
    errBox.className = "jd-missing";
    errBox.textContent = `加载产物失败：${err.message || "未知错误"}`;
    el.modalBody.appendChild(errBox);
    return;
  }
  if (state.activeModalIndex !== targetIdx || state.activeModalTab !== tabKey) return;

  el.modalBody.textContent = "";
  if (tabKey === "greeting") {
    const rawGreeting = String((artifacts && artifacts.boss_greeting) || "").trim();
    el.modalBody.appendChild(renderArtifactToolbar(outInfo, rawGreeting, "复制全部话术"));
    if (!rawGreeting) {
      const empty = document.createElement("div");
      empty.className = "jd-missing";
      empty.textContent = `目录 ${outInfo.latest_dir_name} 中未找到 boss_greeting.txt。`;
      el.modalBody.appendChild(empty);
      return;
    }
    const sections = parseGreetingSections(rawGreeting);
    for (const sec of sections) {
      const card = document.createElement("div");
      card.className = "greeting-card";
      const head = document.createElement("div");
      head.className = "greeting-card-head";
      const title = document.createElement("div");
      title.className = "greeting-card-title";
      title.textContent = sec.title;
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-sm";
      copyBtn.textContent = "一键复制";
      copyBtn.addEventListener("click", () => copyTextWithFallback(sec.body, `已复制：${sec.title}`));
      head.append(title, copyBtn);

      const body = document.createElement("div");
      body.className = "greeting-card-body";
      body.textContent = sec.body;
      card.append(head, body);
      el.modalBody.appendChild(card);
    }
    return;
  }

  const rawAnalysis = String((artifacts && artifacts.match_analysis) || (artifacts && artifacts.patch_note) || "").trim();
  el.modalBody.appendChild(renderArtifactToolbar(outInfo, rawAnalysis, "复制全文"));
  if (!rawAnalysis) {
    const empty = document.createElement("div");
    empty.className = "jd-missing";
    empty.textContent = `目录 ${outInfo.latest_dir_name} 中未找到 match_analysis.md 或 patch_note.md。`;
    el.modalBody.appendChild(empty);
    return;
  }
  renderSafeMarkdown(el.modalBody, rawAnalysis);
}

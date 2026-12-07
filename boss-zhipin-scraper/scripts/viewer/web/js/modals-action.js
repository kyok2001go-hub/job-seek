import { saveAnnotationPatch } from "./api.js";
import { el, getAnnotation, showToast, state } from "./state.js";

export function openBatchPriorityModal() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要设置优先级的岗位");
    return;
  }
  el.batchPriorityCountText.textContent = `已选择 ${selectedRows.length} 个岗位`;
  el.batchPriorityModalSelect.value = "__unset__";
  el.batchPriorityModalSelect.className = "priority-select priority-none batch-status-modal-select";
  el.batchPriorityConfirmBtn.disabled = true;
  el.batchPriorityModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => el.batchPriorityModalSelect.focus(), 0);
}

export function closeBatchPriorityModal() {
  el.batchPriorityModal.classList.remove("open");
  if (
    !el.detailModal.classList.contains("open")
    && !el.noteModal.classList.contains("open")
    && !el.batchStatusModal.classList.contains("open")
  ) {
    document.body.classList.remove("modal-open");
  }
}

export function openBatchStatusModal() {
  const selectedRows = state.mergedRows.filter(r => state.selectedKeys.has(r.annKey));
  if (!selectedRows.length) {
    showToast("请先勾选需要修改状态的岗位");
    return;
  }
  el.batchStatusCountText.textContent = `已选择 ${selectedRows.length} 个岗位`;
  el.batchStatusModalSelect.value = "";
  el.batchStatusModalSelect.className = "status-select status-pending batch-status-modal-select";
  el.batchStatusConfirmBtn.disabled = true;
  el.batchStatusModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => el.batchStatusModalSelect.focus(), 0);
}

export function closeBatchStatusModal() {
  el.batchStatusModal.classList.remove("open");
  if (
    !el.detailModal.classList.contains("open")
    && !el.noteModal.classList.contains("open")
    && !el.batchPriorityModal.classList.contains("open")
  ) {
    document.body.classList.remove("modal-open");
  }
}

export function openNoteModal(row) {
  if (!row) return;
  const ann = getAnnotation(row.annKey);
  state.editingNoteKey = row.annKey;
  state.editingNoteRow = row;
  const title = String((row.job && row.job.title) || "(未命名岗位)");
  const company = String((row.job && row.job.boss_name) || (row.detail && row.detail.company) || "");
  el.noteModalSubtitle.textContent = company ? `${title} · ${company}` : title;
  el.noteTextarea.value = ann.note || "";
  el.noteCharCount.textContent = `${el.noteTextarea.value.length} / 2000`;
  el.noteModal.classList.add("open");
  document.body.classList.add("modal-open");
  setTimeout(() => {
    el.noteTextarea.focus();
    const len = el.noteTextarea.value.length;
    el.noteTextarea.setSelectionRange(len, len);
  }, 0);
}

export function closeNoteModal() {
  el.noteModal.classList.remove("open");
  state.editingNoteKey = "";
  state.editingNoteRow = null;
  if (
    !el.detailModal.classList.contains("open")
    && !el.batchStatusModal.classList.contains("open")
    && !el.batchPriorityModal.classList.contains("open")
  ) {
    document.body.classList.remove("modal-open");
  }
}

export async function saveNoteFromModal() {
  const row = state.editingNoteRow;
  if (!row) return;
  const text = el.noteTextarea.value.trim();
  const ok = await saveAnnotationPatch(row, { note: text }, text ? "备注已保存" : "备注已清空");
  if (ok) {
    closeNoteModal();
  }
}

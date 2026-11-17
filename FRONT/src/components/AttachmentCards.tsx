import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  attachmentText,
  attachmentUrl,
  type Attachment,
} from "../lib/attachments";
import type { DraftAttachment } from "../lib/useAttachmentDraft";

type Card = {
  key: string;
  name: string;
  size: number;
  mime: string;
  preview?: string;
  status?: string;
  error?: string;
  attachment?: Attachment;
};

function sizeLabel(size: number) {
  return size < 1024 * 1024
    ? `${Math.max(1, Math.ceil(size / 1024))} KB`
    : `${(size / 1024 / 1024).toFixed(1)} MB`;
}

/** 彩色文件标记和小缩略图，草稿/消息共用同一套卡片。 */
export function AttachmentCards({
  files,
  drafts,
  onRemove,
  onReplace,
  onError,
}: {
  files?: Attachment[];
  drafts?: DraftAttachment[];
  onRemove?: (key: string) => void;
  onReplace?: (key: string, file: File) => void;
  onError?: (message: string) => void;
}) {
  const [preview, setPreview] = useState<Card | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const cards: Card[] = drafts
    ? drafts.map((item) => ({
        ...item,
        name: item.file.name,
        size: item.file.size,
        mime: item.file.type,
      }))
    : (files ?? []).map((file) => ({
        key: file.id,
        name: file.name,
        size: file.size,
        mime: file.mime,
        attachment: file,
      }));
  useEffect(() => {
    if (preview) dialog.current?.showModal();
  }, [preview]);
  const open = async (card: Card) => {
    setPreview(card);
    setText(null);
    if (card.mime === "text/plain" || card.mime === "text/markdown") {
      setLoading(true);
      try {
        setText(
          drafts?.find((d) => d.key === card.key)
            ? await drafts.find((d) => d.key === card.key)!.file.text()
            : card.attachment
              ? await attachmentText(card.attachment)
              : "",
        );
      } catch {
        onError?.("附件内容没有读取成功，请重新打开");
        setPreview(null);
      } finally {
        setLoading(false);
      }
    }
  };
  if (!cards.length) return null;
  return (
    <>
      <div className="attachment-list" aria-label="附件">
        {cards.map((card) => {
          const image =
            card.mime.startsWith("image/") || card.attachment?.kind === "image";
          const kind = image
            ? "image"
            : card.name.toLowerCase().endsWith(".pdf")
              ? "pdf"
              : card.name.toLowerCase().endsWith(".docx")
                ? "word"
                : "text";
          return (
            <div
              className="attachment-card"
              key={card.key}
              data-kind={kind}
              data-status={card.status}
            >
              <button
                className="attachment-open"
                type="button"
                onClick={() => void open(card)}
                aria-label={`预览附件 ${card.name}`}
              >
                {image ? (
                  <img
                    className="attachment-thumb"
                    src={
                      card.preview ||
                      (card.attachment &&
                        attachmentUrl(card.attachment, "thumbnail"))
                    }
                    alt=""
                  />
                ) : (
                  <span className="attachment-file-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 28" fill="none">
                      <path
                        d="M4 1h10l6 6v19H4z"
                        fill="currentColor"
                        opacity=".12"
                      />
                      <path
                        d="M14 1v7h6M7 13h10M7 17h10M7 21h6"
                        stroke="currentColor"
                        strokeWidth="1.5"
                      />
                    </svg>
                    <b>
                      {kind === "pdf" ? "PDF" : kind === "word" ? "W" : "TXT"}
                    </b>
                  </span>
                )}
                <span className="attachment-info">
                  <strong title={card.name}>{card.name}</strong>
                  <small>
                    {card.status === "uploading"
                      ? "上传并解析中…"
                      : card.error ||
                        `${sizeLabel(card.size)}${card.attachment?.pageCount ? ` · ${card.attachment.pageCount} 页/段` : ""}`}
                  </small>
                </span>
              </button>
              {onRemove && (
                <button
                  className="attachment-remove"
                  type="button"
                  onClick={() => onRemove(card.key)}
                  aria-label={`移除附件 ${card.name}`}
                >
                  ×
                </button>
              )}
            </div>
          );
        })}
      </div>
      {preview &&
        createPortal(
          <dialog
            className="attachment-dialog"
            ref={dialog}
            onCancel={() => setPreview(null)}
            onClose={() => setPreview(null)}
            onClick={(event) => {
              if (event.target === event.currentTarget) setPreview(null);
            }}
          >
            <div className="attachment-dialog-inner">
              <header>
                <strong>{preview.name}</strong>
                <button
                  type="button"
                  onClick={() => setPreview(null)}
                  aria-label="关闭附件预览"
                >
                  ×
                </button>
              </header>
              {preview.mime.startsWith("image/") ||
              preview.attachment?.kind === "image" ? (
                <img
                  className="attachment-large"
                  src={
                    preview.preview ||
                    (preview.attachment && attachmentUrl(preview.attachment))
                  }
                  alt={preview.name}
                />
              ) : text !== null ? (
                <textarea
                  className="attachment-text"
                  aria-label="附件文本内容"
                  value={text}
                  readOnly={!onReplace}
                  onChange={(event) => setText(event.target.value)}
                />
              ) : loading ? (
                <p role="status">正在读取…</p>
              ) : preview.attachment?.mime === "application/pdf" ? (
                <iframe
                  className="attachment-pdf"
                  title={preview.name}
                  src={attachmentUrl(preview.attachment)}
                />
              ) : (
                <p className="attachment-preview-note">
                  文档已就绪，可下载原文件查看；发送后由助手读取段落和表格。
                </p>
              )}
              <footer>
                {preview.attachment && (
                  <a href={attachmentUrl(preview.attachment, "download")}>
                    下载原文件
                  </a>
                )}
                {onReplace && text !== null && (
                  <button
                    className="attachment-save"
                    type="button"
                    onClick={() => {
                      onReplace(
                        preview.key,
                        new File([text], preview.name, { type: preview.mime }),
                      );
                      setPreview(null);
                    }}
                  >
                    保存附件修改
                  </button>
                )}
              </footer>
            </div>
          </dialog>,
          document.body,
        )}
    </>
  );
}

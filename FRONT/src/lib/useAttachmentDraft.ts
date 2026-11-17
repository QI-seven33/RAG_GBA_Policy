import { useCallback, useEffect, useRef, useState } from "react";
import { newThreadId } from "./chat";
import {
  removeAttachment,
  uploadAttachment,
  type Attachment,
} from "./attachments";

export type DraftAttachment = {
  key: string;
  file: File;
  preview?: string;
  status: "uploading" | "ready" | "error";
  error?: string;
  attachment?: Attachment;
  controller: AbortController;
};

/** 草稿附件的上传/移除与清理，和已发送消息的附件引用分开管理。 */
export function useAttachmentDraft(notify: (message: string) => void) {
  const [items, setItems] = useState<DraftAttachment[]>([]);
  const current = useRef<DraftAttachment[]>([]);
  const draftId = useRef(newThreadId());
  const commit = useCallback((next: DraftAttachment[]) => {
    current.current = next;
    setItems(next);
  }, []);

  const addFiles = useCallback(
    (files: File[]) => {
      const accepted = files.slice(0, Math.max(0, 10 - current.current.length));
      if (accepted.length < files.length) notify("每条消息最多添加 10 个附件");
      const additions = accepted
        .filter((file) => {
          if (file.size > 20 * 1024 * 1024) {
            notify(`${file.name} 超过 20 MB`);
            return false;
          }
          return true;
        })
        .map((file) => ({
          key: newThreadId(),
          file,
          status: "uploading" as const,
          preview: file.type.startsWith("image/")
            ? URL.createObjectURL(file)
            : undefined,
          controller: new AbortController(),
        }));
      commit([...current.current, ...additions]);
      for (const item of additions) {
        void uploadAttachment(
          item.file,
          draftId.current,
          item.controller.signal,
        )
          .then((attachment) => {
            if (!current.current.some((entry) => entry.key === item.key)) {
              void removeAttachment(attachment).catch(() => {});
              return;
            }
            commit(
              current.current.map((entry) =>
                entry.key === item.key
                  ? { ...entry, status: "ready", attachment }
                  : entry,
              ),
            );
          })
          .catch((error) => {
            if (item.controller.signal.aborted) return;
            commit(
              current.current.map((entry) =>
                entry.key === item.key
                  ? {
                      ...entry,
                      status: "error",
                      error:
                        error instanceof Error
                          ? error.message
                          : "上传失败，请重新添加",
                    }
                  : entry,
              ),
            );
          });
      }
      return additions.length;
    },
    [commit, notify],
  );

  const remove = useCallback(
    (key: string) => {
      const item = current.current.find((entry) => entry.key === key);
      if (!item) return;
      item.controller.abort();
      if (item.preview) URL.revokeObjectURL(item.preview);
      if (item.attachment)
        void removeAttachment(item.attachment).catch(() => {});
      commit(current.current.filter((entry) => entry.key !== key));
    },
    [commit],
  );

  const clear = useCallback(
    (discard = true) => {
      for (const item of current.current) {
        item.controller.abort();
        if (item.preview) URL.revokeObjectURL(item.preview);
        if (discard && item.attachment)
          void removeAttachment(item.attachment).catch(() => {});
      }
      commit([]);
    },
    [commit],
  );

  useEffect(
    () => () => {
      for (const item of current.current) {
        item.controller.abort();
        if (item.preview) URL.revokeObjectURL(item.preview);
        // 页面关闭不发删除请求；24 小时草稿回收负责清理。
      }
      current.current = [];
    },
    [],
  );

  return {
    items,
    draftId: draftId.current,
    addFiles,
    remove,
    clear,
    ready: items.every((item) => item.status === "ready"),
    attachments: items.flatMap((item) =>
      item.attachment ? [item.attachment] : [],
    ),
  };
}

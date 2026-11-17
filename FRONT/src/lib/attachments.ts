import { API_BASE, ChatError, WORKSPACE_ID } from "./chat";

export type Attachment = {
  id: string;
  name: string;
  mime: string;
  kind: "image" | "document";
  size: number;
  pageCount: number;
  accessKey: string;
};

export const LONG_TEXT = 4000;
export const ATTACHMENT_ACCEPT =
  ".jpg,.jpeg,.png,.gif,.webp,.pdf,.docx,.txt,.md";

export function attachmentUrl(
  file: Attachment,
  mode: "original" | "thumbnail" | "download" = "original",
) {
  const params = new URLSearchParams({ key: file.accessKey });
  if (mode === "thumbnail") params.set("thumbnail", "true");
  if (mode === "download") params.set("download", "true");
  return `${API_BASE}/api/attachments/${encodeURIComponent(file.id)}/content?${params}`;
}

async function readResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new ChatError(
      "http",
      typeof body.detail === "string"
        ? body.detail
        : body.message || `附件处理失败（${response.status}）`,
    );
  return body.data;
}

export async function uploadAttachment(
  file: File,
  draftId: string,
  signal: AbortSignal,
): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file);
  form.append("workspace_id", WORKSPACE_ID);
  form.append("draft_id", draftId);
  return readResponse(
    await fetch(`${API_BASE}/api/attachments`, {
      method: "POST",
      body: form,
      signal,
    }),
  );
}

export async function removeAttachment(file: Attachment) {
  await fetch(
    `${API_BASE}/api/attachments/${encodeURIComponent(file.id)}?${new URLSearchParams({ key: file.accessKey })}`,
    { method: "DELETE" },
  );
}

export async function attachmentText(file: Attachment): Promise<string> {
  const data = await readResponse(
    await fetch(
      `${API_BASE}/api/attachments/${encodeURIComponent(file.id)}/text?${new URLSearchParams({ key: file.accessKey })}`,
    ),
  );
  return data.text;
}

export function textFile(text: string, name = "粘贴的文本.txt") {
  return new File([text], name, { type: "text/plain" });
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

async function apiFetch(input, init) {
  const response = await fetch(`${API_BASE}${input}`, init);

  if (!response.ok) {
    let message = response.statusText;
    try {
      const payload = await response.json();
      const firstError = payload.errors
        ? Object.values(payload.errors).flat().find((value) => typeof value === "string")
        : null;
      message = payload.error || payload.message || payload.details || firstError || message;
    } catch {
      // Ignore JSON parsing failure and keep the status text.
    }
    throw new Error(message);
  }

  if (response.status === 204) {
    return undefined;
  }

  return response.json();
}

async function apiFetchBinary(input, init) {
  const response = await fetch(`${API_BASE}${input}`, init);

  if (!response.ok) {
    let message = response.statusText;

    try {
      const payload = await response.json();
      message = payload.error || payload.message || payload.details || message;
    } catch {
      // Ignore parsing failures and keep the status text.
    }

    throw new Error(message);
  }

  return response;
}

export async function fetchDocuments() {
  const payload = await apiFetch("/api/documents");
  return payload.documents;
}

export async function uploadDocument(file, language) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("language", language || "Bosanski");

  const payload = await apiFetch("/api/documents/upload", {
    method: "POST",
    body: formData,
  });

  return payload.document;
}

export async function transcribeDocument(documentId) {
  const payload = await apiFetch(`/api/documents/${documentId}/transcribe`, {
    method: "POST",
  });

  return payload.document;
}

export async function updateWord(documentId, wordId, text) {
  const payload = await apiFetch(`/api/documents/${documentId}/words/${wordId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      text,
      accepted: true,
      confidence: 100,
    }),
  });

  return payload.document;
}

export async function acceptAllWords(documentId) {
  const payload = await apiFetch(`/api/documents/${documentId}/accept-all`, {
    method: "POST",
  });

  return payload.document;
}

export async function deleteDocument(documentId) {
  await apiFetch(`/api/documents/${documentId}`, {
    method: "DELETE",
  });
}

export async function saveTransliteration(documentId, modelKey) {
  const payload = await apiFetch(`/api/documents/${documentId}/transliteration/save`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      modelKey,
    }),
  });

  return payload.document;
}

export async function downloadFolder(folderKey) {
  const response = await apiFetchBinary(`/api/folders/${folderKey}/download`);
  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const fileName = match?.[1] || `bosancica-${folderKey}.zip`;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = fileName;
  link.click();

  URL.revokeObjectURL(url);
}

const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export function clearSession() {
  ["access_token", "user_id", "full_name"].forEach((key) => localStorage.removeItem(key));
}

export async function api(path, { method = "GET", body, signal, publicRequest = false } = {}) {
  const token = localStorage.getItem("access_token");
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method, signal,
      headers: {
        ...(body !== undefined && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
        ...(!publicRequest && token ? { Authorization: `Bearer ${token}` } : {}),
      },
      ...(body !== undefined ? { body: body instanceof FormData ? body : JSON.stringify(body) } : {}),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Could not connect to the API. Check that the backend is running and try again.", { cause: error });
  }
  const data = await response.json().catch((error) => {
    if (error.name === "AbortError") throw error;
    return null;
  });
  if (!response.ok) {
    if (response.status === 401 && !publicRequest) {
      clearSession();
      window.dispatchEvent(new Event("session-expired"));
    }
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => `${item.loc?.slice(1).join(".") || "Input"}: ${item.msg}`).join("; ")
      : typeof detail === "string" ? detail : `Request failed (${response.status}). Please try again.`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return data;
}

export async function downloadFile(path, filename) {
  const token = localStorage.getItem("access_token");
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  } catch (error) {
    throw new Error("Could not connect to the API to download the template.", { cause: error });
  }
  if (!response.ok) {
    if (response.status === 401) {
      clearSession();
      window.dispatchEvent(new Event("session-expired"));
    }
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "Template download failed. Please try again.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

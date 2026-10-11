import { useEffect, useState } from "react";
import { api } from "./api";

// Keep API errors out of table data and cancel reads when a page is left.
export default function useApi(path, initialValue = null) {
  const [result, setResult] = useState({ path: null, version: -1, data: initialValue, error: null });
  const [version, setVersion] = useState(0);
  const expectsList = Array.isArray(initialValue);
  useEffect(() => {
    const controller = new AbortController();
    api(path, { signal: controller.signal }).then((result) => {
      if (expectsList && !Array.isArray(result)) throw new Error("The API returned an unexpected response.");
      if (!controller.signal.aborted) setResult({ path, version, data: result, error: null });
    }).catch((failure) => {
      if (!controller.signal.aborted && failure.name !== "AbortError") setResult({ path, version, data: initialValue, error: failure });
    });
    return () => controller.abort();
  // initialValue only supplies the empty shape; array literals must not restart a request.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, version, expectsList]);
  const current = result.path === path && result.version === version;
  const reload = () => setVersion((value) => value + 1);
  return { data: result.path === path ? result.data : initialValue, loading: !current, error: current ? result.error : null, reload };
}

(() => {
  "use strict";

  // The fragment never enters HTTP requests or referrers. Keep the token scoped
  // to this tab, including during navigation to a case's stable job-ID URL.
  const key = "deerstalker.desktop-session";
  const token = new URLSearchParams(location.hash.slice(1)).get("session");
  if (token) {
    sessionStorage.setItem(key, token);
    history.replaceState(null, "", location.pathname + location.search);
  }
  const nativeFetch = window.fetch.bind(window);
  window.fetch = (input, options) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) {
      return nativeFetch(input, options);
    }
    const headers = new Headers(options?.headers || (input instanceof Request ? input.headers : undefined));
    const credential = sessionStorage.getItem(key);
    if (credential) headers.set("Authorization", "Bearer " + credential);
    return nativeFetch(input, { ...options, headers, redirect: "error", cache: "no-store" });
  };
})();

/**
 * Stand-in for ComfyUI's scripts/api.js, redirected to by hooks.mjs.
 */

export const api = {
  /**
   * Real ComfyUI prefixes the server's base path and `/api` here, which
   * is why gallery.js calls this instead of a bare fetch(). The stub
   * delegates to the global fetch the tests already stub out.
   */
  fetchApi(route, options) {
    return fetch(route, options);
  },
};

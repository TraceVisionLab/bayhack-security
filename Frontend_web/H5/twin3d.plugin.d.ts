import type { Plugin } from "vite";

/**
 * Serves the station twin page (<repo>/3D_generation) at /twin3d/ in dev and
 * copies it into the build output. The implementation is plain JS because it
 * needs Node built-ins and this project carries no Node typings.
 */
export default function twin3d(): Plugin;

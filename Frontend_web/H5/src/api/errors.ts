/** Failure with an HTTP status (0 when no response) and a stable error code. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly serverMessage?: string;

  constructor(status: number, code: string, requestId?: string, serverMessage?: string) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.serverMessage = serverMessage;
  }
}

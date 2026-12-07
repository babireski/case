/** Typed errors raised by the API client. Messages keep the server detail (Portuguese) when there is one. */

/** One entry of the list FastAPI returns for a 422 response. */
export interface ValidationDetail {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

/** Base class of every error raised by the client. */
export abstract class ApiError extends Error {
  /** HTTP status, or null when no response was received. */
  abstract readonly status: number | null;

  constructor(message: string) {
    super(message);
    this.name = new.target.name;
  }
}

/** The request did not reach the API: connection failure or timeout. */
export class NetworkError extends ApiError {
  readonly status = null;
  /** True when the request was aborted by the client timeout. */
  readonly timedOut: boolean;

  constructor(message = "API indisponível", timedOut = false) {
    super(message);
    this.timedOut = timedOut;
  }
}

/** 401: missing, invalid or expired token, or wrong credentials. */
export class UnauthorizedError extends ApiError {
  readonly status = 401;
}

/** 503: the API is up but its database is not. */
export class UnavailableError extends ApiError {
  readonly status = 503;
}

/** 422: the API rejected a parameter. */
export class ValidationError extends ApiError {
  readonly status = 422;
  readonly details: ValidationDetail[];

  constructor(message: string, details: ValidationDetail[] = []) {
    super(message);
    this.details = details;
  }
}

/** Any other unexpected response (other 4xx, 5xx other than 503, malformed body). */
export class ServerError extends ApiError {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

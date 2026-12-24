export class ApiError extends Error {
  constructor(readonly problems: string[]) {
    super(problems.join("; "));
  }
}

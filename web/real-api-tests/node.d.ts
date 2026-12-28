// The few parts of Node these tests use. @types/node is not on the approved list.
declare module "node:child_process" {
  export function execFile(
    file: string,
    args: readonly string[],
    options: { cwd: string },
    done: (error: Error | null, stdout: string) => void,
  ): void;
}

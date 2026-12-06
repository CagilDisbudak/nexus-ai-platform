import { describe, expect, it } from "vitest";

import { answerSegments, MAX_UPLOAD_BYTES, validateFile } from "@/features/knowledge/labels";

function fileOf(name: string, size: number): File {
  const file = new File(["x"], name);
  Object.defineProperty(file, "size", { value: size });
  return file;
}

describe("validateFile", () => {
  it("accepts the server's types and rejects others, empty, and oversized files", () => {
    for (const name of ["a.pdf", "B.DOCX", "c.md", "d.markdown", "e.txt", "f.html", "g.csv"])
      expect(validateFile(fileOf(name, 10))).toBeNull();
    expect(validateFile(fileOf("tool.exe", 10))).toMatch(/Unsupported file type/);
    expect(validateFile(fileOf("noextension", 10))).toMatch(/Unsupported file type/);
    expect(validateFile(fileOf("empty.md", 0))).toBe("The file is empty.");
    expect(validateFile(fileOf("big.pdf", MAX_UPLOAD_BYTES + 1))).toBe(
      "Files are limited to 20 MB.",
    );
    expect(validateFile(fileOf("max.pdf", MAX_UPLOAD_BYTES))).toBeNull();
  });
});

describe("answerSegments", () => {
  it("turns known markers into citations and leaves unknown ones as text", () => {
    expect(answerSegments("Refunds take 14 days [1]. Cards [2][9].", new Set([1, 2]))).toEqual([
      { kind: "text", text: "Refunds take 14 days " },
      { kind: "citation", number: 1 },
      { kind: "text", text: ". Cards " },
      { kind: "citation", number: 2 },
      { kind: "text", text: "[9]." },
    ]);
  });
});

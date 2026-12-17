// Phone numbers must never reach the screen. The backend already masks transcripts;
// this is defence in depth for anything rendered from a transcript field.

const MASK = "[number hidden]";
// A run of 7+ digits, optionally prefixed by + or (, with spaces, dots, dashes or parens between digits.
const PHONE_RUN = /(?<![\w])(?:\+|\()?\d(?:[\s().-]{0,2}\d){6,}(?![\w])/g;

export function maskTranscript(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(PHONE_RUN, MASK);
}

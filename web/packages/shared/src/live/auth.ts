import { confirmSignIn, fetchAuthSession, getCurrentUser, signIn, signOut } from "aws-amplify/auth";

export type SignInResult = "signed-in" | "new-password-required";

export async function currentStaffUser(): Promise<string | null> {
  try {
    const session = await fetchAuthSession();
    if (!session.tokens) return null;
    return (await getCurrentUser()).username;
  } catch {
    return null;
  }
}

export async function staffSignIn(username: string, password: string): Promise<SignInResult> {
  const out = await signIn({ username, password });
  if (out.isSignedIn) return "signed-in";
  if (out.nextStep.signInStep === "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED") return "new-password-required";
  throw new Error(`Unsupported sign-in step: ${out.nextStep.signInStep}`);
}

export async function staffSetNewPassword(newPassword: string): Promise<void> {
  const out = await confirmSignIn({ challengeResponse: newPassword });
  if (!out.isSignedIn) throw new Error(`Unsupported sign-in step: ${out.nextStep.signInStep}`);
}

export const staffSignOut = (): Promise<void> => signOut();

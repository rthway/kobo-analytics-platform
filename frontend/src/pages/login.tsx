import { zodResolver } from "@hookform/resolvers/zod";
import { useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert, Button, Field, Input } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function Panel({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-sm rounded-lg border border-line bg-surface p-6">
        <img src="/icon.svg" alt="" className="mb-4 size-10" />
        <h1 className="text-lg font-semibold">{title}</h1>
        <p className="mt-1 mb-5 text-ink-2">{text}</p>
        {children}
      </div>
    </main>
  );
}

const loginSchema = z.object({
  email: z.string().trim().min(1, "Enter your email"),
  password: z.string().min(1, "Enter your password"),
  otp: z.string().trim().optional(),
});

export function Login() {
  const { signIn } = useAuth();
  const [needsCode, setNeedsCode] = useState(false);
  const [error, setError] = useState("");
  const form = useForm({ resolver: zodResolver(loginSchema), defaultValues: { email: "", password: "", otp: "" } });
  const { errors, isSubmitting } = form.formState;
  const submit = form.handleSubmit(async ({ email, password, otp }) => {
    setError("");
    try {
      await signIn(email, password, otp);
    } catch (e) {
      if (e instanceof ApiError && e.message === "mfa_required") setNeedsCode(true);
      else setError((e as Error).message);
    }
  });
  return (
    <Panel title="Nutrition Data Platform" text="Sign in with the account your administrator gave you.">
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Alert>{error}</Alert>}
        <Field label="Email" error={errors.email?.message}>{(p) => <Input {...p} type="email" autoComplete="username" autoFocus {...form.register("email")} />}</Field>
        <Field label="Password" error={errors.password?.message}>{(p) => <Input {...p} type="password" autoComplete="current-password" {...form.register("password")} />}</Field>
        {needsCode && <Field label="6-digit code" hint="From your authenticator app">{(p) => <Input {...p} inputMode="numeric" autoComplete="one-time-code" autoFocus {...form.register("otp")} />}</Field>}
        <Button type="submit" className="w-full" busy={isSubmitting}>Sign in</Button>
        <p className="text-xs text-ink-2">Forgot your password? Ask your administrator to reset it.</p>
      </form>
    </Panel>
  );
}

const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Enter your current password"),
    new_password: z.string().min(12, "Use at least 12 characters")
      .refine((v) => [/[a-z]/, /[A-Z]/, /\d/, /[^\w\s]/].filter((r) => r.test(v)).length >= 3, "Mix three of: lower case, upper case, digits, symbols"),
    repeat: z.string(),
  })
  .refine((v) => v.new_password === v.repeat, { path: ["repeat"], message: "The passwords do not match" });

export function PasswordForm({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState("");
  const form = useForm({ resolver: zodResolver(passwordSchema), defaultValues: { current_password: "", new_password: "", repeat: "" } });
  const { errors, isSubmitting } = form.formState;
  const submit = form.handleSubmit(async ({ current_password, new_password }) => {
    setError("");
    try {
      await api.post("/auth/change-password", { current_password, new_password });
      form.reset();
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  });
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      {error && <Alert>{error}</Alert>}
      <Field label="Current password" error={errors.current_password?.message}>{(p) => <Input {...p} type="password" autoComplete="current-password" {...form.register("current_password")} />}</Field>
      <Field label="New password" error={errors.new_password?.message} hint="At least 12 characters">{(p) => <Input {...p} type="password" autoComplete="new-password" {...form.register("new_password")} />}</Field>
      <Field label="Repeat new password" error={errors.repeat?.message}>{(p) => <Input {...p} type="password" autoComplete="new-password" {...form.register("repeat")} />}</Field>
      <Button type="submit" busy={isSubmitting}>Change password</Button>
    </form>
  );
}

export function ChangePassword() {
  const { reload, signOut } = useAuth();
  return (
    <Panel title="Choose a new password" text="You are using a temporary password. Replace it to continue.">
      <PasswordForm onDone={() => void reload()} />
      <button type="button" className="mt-4 text-xs text-ink-2 underline" onClick={() => void signOut()}>Sign out</button>
    </Panel>
  );
}

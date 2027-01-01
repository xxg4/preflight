export function SignupForm() {
  return (
    <form action="/api/signup" method="post">
      <input name="email" type="email" required />
      <label>
        <input type="checkbox" name="consent" required />
        I agree to the <a href="/privacy">Privacy Policy</a>
      </label>
      <button type="submit">Create account</button>
    </form>
  );
}

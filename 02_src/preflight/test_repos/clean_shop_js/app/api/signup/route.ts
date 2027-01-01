import { NextResponse } from "next/server";
import { Pool } from "pg";

const db = new Pool();

export async function POST(request: Request) {
  const form = await request.formData();
  if (!form.get("consent")) {
    return NextResponse.json({ error: "Consent to the privacy policy is required" }, { status: 400 });
  }

  const user = await db.query("INSERT INTO users (email) VALUES ($1) RETURNING id", [form.get("email")]);
  await db.query(
    "INSERT INTO consents (user_id, purpose, policy_version) VALUES ($1, 'account', '2026-09-01')",
    [user.rows[0].id],
  );
  return NextResponse.json({ id: user.rows[0].id }, { status: 201 });
}

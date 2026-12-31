export async function POST(request: Request) {
  const upstream = await fetch(
    `${process.env.RAG_API_URL ?? "http://127.0.0.1:8090"}/api/documents`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
      cache: "no-store",
    },
  );
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: { "Content-Type": "application/json" },
  });
}

"""The page a table's QR code opens on a phone (GET /join): a button that opens the phone app with this
server's address filled in, and the address itself to copy. The page works the address out from its own, so
it's right wherever the server runs. Opening it also wakes a free Render server that had gone to sleep."""

JOIN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Join the table - Demons &amp; Despair</title>
<style>
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
         background: #000; color: #ddd; font: 17px/1.5 system-ui, sans-serif; }
  main { max-width: 24rem; padding: 24px; text-align: center; }
  h1 { color: #cc2222; font-family: serif; margin: 0 0 8px; }
  a, button { display: block; box-sizing: border-box; width: 100%; padding: 14px; border-radius: 8px;
              font: inherit; font-weight: bold; text-decoration: none; }
  a { background: #8b0000; color: #fff; margin: 24px 0; }
  button { background: none; color: #ddd; border: 1px solid #555; }
  code { display: block; margin: 8px 0 12px; overflow-wrap: anywhere; user-select: all; color: #d4af37; }
  small { color: #999; }
</style>
</head>
<body>
<main>
  <h1>Demons &amp; Despair</h1>
  <p>The table is ready. Open the app, type your name and press Connect.</p>
  <a id="open" href="#">Open the app</a>
  <small>Nothing happened? The app isn't installed, or is an older version. You can also type this address
  on its Tables screen:</small>
  <code id="address"></code>
  <button id="copy" type="button">Copy the address</button>
</main>
<script>
  const address = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws";
  document.getElementById("open").href = "demonsanddespair://join?table=" + encodeURIComponent(address);
  document.getElementById("address").textContent = address;
  const copy = document.getElementById("copy");
  // (browsers only allow copying from a page over https)
  if (!navigator.clipboard) copy.hidden = true;
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(address); copy.textContent = "Copied"; }
    catch (error) { copy.textContent = "Couldn't copy: hold on the address instead"; }
  };
</script>
</body>
</html>
"""

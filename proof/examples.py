"""In-memory demo sites served through the same browser interface as real apps."""

STYLE = """<!doctype html><meta charset=utf-8><style>
body{background:#f3f0e9;margin:80px auto;max-width:660px;font:22px system-ui;color:#183b36}
main{padding:42px;background:white;border-radius:14px}h1{margin-top:12px;letter-spacing:-1.6px}
input,select,button{font:inherit;padding:14px;border-radius:6px;border:1px solid #b8c9be}
button{background:#12665c;color:white;cursor:pointer}small{color:#12665c;font-weight:bold}
li,output{display:block;padding:22px 0;border-bottom:1px solid #ebeee6}
</style>"""

EXAMPLES = {
    "/tasks": STYLE
    + """<title>Daybook</title><main><small>DAYBOOK / TODAY</small><h1>My tasks</h1>
    <form><input aria-label="New task" placeholder="New task" required> <button>Add</button></form>
    <ul style="padding:0"><li>Pack orders</li></ul></main>
    <script>document.querySelector("form").onsubmit=e=>{e.preventDefault();const input=e.target.querySelector('input');
    let li=document.createElement("li");li.textContent=input.value;document.querySelector("ul").prepend(li);input.value=""}</script>""",
    "/shop": STYLE
    + """<title>Paperworks</title><main><small>PAPERWORKS / SHOP</small><h1>Field notebook</h1>
    <label>Size <select><option>Pocket</option><option>Large</option></select></label> <button>Add to cart</button>
    <output>Empty cart</output></main><script>document.querySelector('button').onclick=()=>{
    document.querySelector('output').textContent=document.querySelector("select").value+" notebook added"}</script>""",
}

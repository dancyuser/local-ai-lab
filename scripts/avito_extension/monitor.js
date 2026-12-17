function show(value) {
  if (!value) return
  document.body.classList.toggle("checking",!!value.checking)
  document.title=value.checking ? "⚠ Авито · нужна проверка" : "Сборщик Авито · Local AI Lab"
  for (const field of ["title","scope","status"]) {
    document.getElementById(field).textContent=value[field] || ""
  }
  for (const field of ["pages","saved","pending"]) {
    document.getElementById(field).textContent=value.progress?.[field]?.toLocaleString("ru-RU") ?? "—"
  }
  const time=new Date(value.at).toLocaleTimeString("ru-RU")
  document.getElementById("stamp").textContent="Цикл "+(value.progress?.run ?? "—")+" · обновлено в "+time
}
chrome.runtime.onMessage.addListener(msg=>{if(msg.monitor)show(msg.monitor)})
chrome.runtime.sendMessage({readMonitor:true}).then(show).catch(()=>{})

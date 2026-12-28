(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  document.querySelectorAll("[data-copy]").forEach(button => {
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        button.textContent = "복사됨";
      } catch { window.prompt("내용 복사", button.dataset.copy); }
    };
  });
  const form = byId("review");
  if (!form) return;
  const contracts = JSON.parse(byId("contracts").textContent);
  const selected = () => form.querySelectorAll("[name=pick]:checked");
  form.addEventListener("change", e => {
    const checkbox = e.target;
    if (checkbox.name !== "pick") return;
    const tr = checkbox.closest("tr");
    const select = tr.querySelector("select");
    if (select && select.length === 1) select.append(byId("categories").content.cloneNode(true));
    tr.querySelectorAll("input:not([name=pick]), select").forEach(el => el.disabled = !checkbox.checked);
    byId("save").disabled = !selected().length;
    byId("save").textContent = selected().length + "건 선택 저장";
  });
  function options(el) {
    const top = el.dataset.top.split(",");
    const list = contracts.filter(c => top.includes(c.id)).sort((a,b) => top.indexOf(a.id)-top.indexOf(b.id));
    if (el.dataset.key.startsWith("b")) list.push({id:"office", name:"사무실 공통"});
    return list.concat(contracts.filter(c => !top.includes(c.id)));
  }
  form.addEventListener("focusin", e => {
    if (!e.target.matches(".contract")) return;
    byId("choices").replaceChildren(...options(e.target).map(c => new Option(c.name,c.name)));
  });
  form.addEventListener("input", e => {
    const el = e.target;
    if (!el.matches(".contract")) return;
    const found = options(el).filter(c => c.name === el.value);
    el.setCustomValidity(el.value && found.length !== 1 ? "목록에서 고유한 계약을 선택하세요." : "");
    form.elements["contract_"+el.dataset.key].value = found.length === 1 ? found[0].id : "";
  });
  form.onsubmit = e => {
    if (selected().length > 200) { e.preventDefault(); alert("한 번에 최대 200건을 선택하세요."); }
    else if (!confirm("선택한 자료와 직접 연결을 GeoFlow에 저장할까요?")) e.preventDefault();
  };
})();

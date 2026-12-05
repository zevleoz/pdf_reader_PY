/* Shared by the plan list and workspace. The server checks the displayed revision. */
document.addEventListener('click', async function (event) {
  var button = event.target.closest('[data-delete-plan]');
  if (!button || button.disabled) return;
  var label = button.dataset.label;
  if (!window.confirm('删除「' + label + '」的发展计划草稿？课程草稿、版本和附件将一并删除，无法撤销。')) return;
  button.disabled = true;
  try {
    var bridge = window.M1PlanWriteBridge;
    var rev = bridge ? bridge.getRev() : Number(button.dataset.rev);
    var response = await fetch('/api/m1/plans/' + button.dataset.deletePlan, {
      method: 'DELETE',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({rev: rev})
    });
    var result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error || '删除失败');
    location.replace('/m1/plans');
  } catch (error) {
    button.disabled = false;
    window.alert(error.message || '删除失败，请刷新后重试');
  }
});

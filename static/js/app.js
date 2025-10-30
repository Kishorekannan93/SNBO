// backend/static/js/app.js
let lineChart, pieChart;
const linkHistory = [];
const MAXH = 40;

function initCharts(){
  const ctx = document.getElementById('lineChart').getContext('2d');
  lineChart = new Chart(ctx, {
    type:'line',
    data:{
      labels: [],
      datasets:[{
        label: 'Total Allocated Mbps (sum)',
        data: [],
        fill:true,
        tension:0.3,
      }]
    },
    options:{
      responsive:true,
      plugins:{legend:{display:false}},
      scales:{y:{beginAtZero:true}}
    }
  });

  const ctx2 = document.getElementById('pieChart').getContext('2d');
  pieChart = new Chart(ctx2, {
    type:'pie',
    data:{
      labels:['High','Medium','Low'],
      datasets:[{data:[0,0,0]}]
    },
    options:{responsive:true}
  });
}

async function fetchLive(){
  try{
    const res = await fetch('/api/live');
    const j = await res.json();
    const flows = j.flows || [];
    // update history
    const total = flows.reduce((s,f)=>s + (f.allocated_mbps||0), 0);
    linkHistory.push(total);
    if(linkHistory.length > MAXH) linkHistory.shift();
    lineChart.data.labels = linkHistory.map((_,i)=>'');
    lineChart.data.datasets[0].data = linkHistory;
    lineChart.update();

    // priority counts
    const cnt = {High:0, Medium:0, Low:0};
    flows.forEach(f=> cnt[f.priority_class] = (cnt[f.priority_class]||0) + 1);
    pieChart.data.datasets[0].data = [cnt.High||0, cnt.Medium||0, cnt.Low||0];
    pieChart.update();

    // flows list
    const container = document.getElementById('flowsList');
    container.innerHTML = '';
    flows.sort((a,b)=> b.allocated_mbps - a.allocated_mbps);
    flows.forEach(f=>{
      const div = document.createElement('div');
      div.className = 'flow-item';
      div.innerHTML = `
        <div class="flow-left">
          <div class="app-name">${f.app_name} <span class="small">(${f.app_type})</span></div>
          <div class="small">Usage: ${f.usage_mbps} Mbps • Allocated: ${f.allocated_mbps} Mbps</div>
        </div>
        <div>
          <div class="priority-badge ${f.priority_class==='High'?'badge-high': (f.priority_class==='Medium'?'badge-med':'badge-low')}">
            ${f.priority_class}
          </div>
        </div>
      `;
      container.appendChild(div);
    });

  }catch(e){
    console.error('live fetch error', e);
  }
}

document.addEventListener('DOMContentLoaded', ()=>{
  initCharts();
  fetchLive();
  setInterval(fetchLive, 1000);

  document.getElementById('btnAdd').onclick = async ()=>{
    const app_type = prompt("app_type (video/voip/gaming/file/web)", "video");
    const usage = prompt("usage_mbps", "15");
    if(!app_type) return;
    await fetch('/api/add', {
      method:'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({app_type: app_type, usage_mbps: parseFloat(usage)})
    });
  };

  document.getElementById('btnExport').onclick = ()=>{
    window.location.href = '/api/report';
  };

  document.getElementById('btnPredict').onclick = async ()=>{
    const txt = document.getElementById('predictInput').value;
    try{
      const arr = JSON.parse(txt);
      const res = await fetch('/api/predict', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({flows: arr})
      });
      const j = await res.json();
      document.getElementById('predictOut').textContent = JSON.stringify(j, null, 2);
    }catch(e){
      alert('Invalid JSON or error: '+e);
    }
  };
});

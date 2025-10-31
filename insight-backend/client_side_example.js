// helper
const b64 = (o) => btoa(unescape(encodeURIComponent(JSON.stringify(o)))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
const pf = b64({Temperature:0.5, Pressure:0.1, Torque:1.2, Humidity:0.6, Voltage:0.3, Watts:0.8});
const rv = b64({Temperature:24.1, Pressure:1.03, Torque:72.0, Humidity:33.1, Voltage:221.0, Watts:1450.0});
const url = `/explain/stream/get?equipment_id=Equipment_1&score=1.1&threshold=0.8&pf=${pf}&rv=${rv}`;
const es = new EventSource(url);
es.onmessage = (e) => console.log(e.data);

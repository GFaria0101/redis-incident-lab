var params = JSON.parse(value);
var request = new HttpRequest();
request.addHeader('Content-Type: application/json');
var response = request.post(params.url, JSON.stringify({
    status: params.event_value === '0' ? 'RESOLVED' : 'PROBLEM',
    alert: params.alert,
    severity: params.severity,
    host: params.host,
    event_id: params.event_id
}));
if (request.getStatus() !== 200) {
    throw 'Receiver answered HTTP ' + request.getStatus() + ': ' + response;
}
return 'OK';

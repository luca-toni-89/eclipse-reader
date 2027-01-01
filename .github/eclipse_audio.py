"""Eclipse: validate the manuscript and produce a private listening copy on request."""
import base64, hashlib, http.client, json, os, pathlib, re, subprocess, sys, tempfile, time, wave
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

VOICE = "de-DE-FlorianMultilingualNeural"
BUCKET = "bloodlegacy-eclipse-audio"
ROOT = pathlib.Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def request(url, headers, payload=None):
    parsed = urlsplit(url)
    require(parsed.scheme == 'https' and parsed.hostname and
            (parsed.hostname.endswith('.backblazeb2.com') or
             ('X-Bz-File-Name' in headers and parsed.hostname.endswith('.backblaze.com')
              and '/b2_upload_file/' in parsed.path) or
             parsed.hostname.endswith('.tts.speech.microsoft.com')), 'Wrong service host')
    conn = http.client.HTTPSConnection(parsed.hostname, timeout=80)
    try:
        conn.request('GET' if payload is None else 'POST', parsed.path + ("?" + parsed.query if parsed.query else ""), payload, headers)
        response = conn.getresponse()
        require(response.status == 200, 'Service returned HTTP ' + str(response.status))
        return response.read()
    finally:
        conn.close()


def authorize():
    pair = ':'.join(os.environ[k].strip() for k in ('B2_KEY_ID','B2_APPLICATION_KEY'))
    auth = 'Basic ' + base64.b64encode(pair.encode()).decode()
    data = json.loads(request('https://api.backblazeb2.com/b2api/v4/b2_authorize_account',
                              {'Authorization': auth}))
    api = data['apiInfo']['storageApi']
    allowed = api['allowed']
    buckets = allowed['buckets']
    require(buckets and len(buckets)==1 and buckets[0]['name']==BUCKET and
            allowed['namePrefix']=='eclipse/' and 'writeFiles' in allowed['capabilities'],
            'Check B2 scope')
    bid = buckets[0]['id']

    def call(method, **args):
        headers = {'Authorization': data['authorizationToken'], 'Content-Type':'application/json'}
        return json.loads(request(api['apiUrl']+'/b2api/v4/b2_'+method, headers,
                                  json.dumps(dict(bucketId=bid, **args)).encode()))
    info = call('list_buckets', accountId=data['accountId'])['buckets']
    require(len(info)==1 and info[0]['bucketType']=='allPrivate', 'Private bucket required')
    print('B2 private bucket verified')
    call.download=api['downloadUrl']
    return call


def parts(lines):
    groups, rows = [], []
    for text, flag in lines:
        require(flag in (0,1) and text.strip(), 'Invalid paragraph')
        if flag:
            if rows:
                groups.append(rows)
                rows = []
            continue
        rows.append(text)
    if rows:
        groups.append(rows)
    return groups


def batches(rows):
    chunk = ''
    for text in rows:
        require(len(text)<2400, 'Paragraph too long')
        if chunk and len(chunk)+len(text)>2400:
            yield chunk.strip()
            chunk = ''
        chunk += text+'\n'
    if chunk:
        yield chunk.strip()


def speak(url, headers, rows, target):
    with wave.open(str(target),'wb') as out:
        out.setparams((1,2,24000,0,'NONE','not compressed'))
        for n,text in enumerate(batches(rows)):
            if n:
                time.sleep(4)
            ssml = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="de-DE">'
                    f'<voice name="{VOICE}"><prosody rate="-4%">'+
                    '<break time="250ms"/>'.join(map(escape,text.splitlines()))+
                    '</prosody></voice></speak>')
            audio = request(url+'/v1',dict(headers, **{'Content-Type':'application/ssml+xml',
                     'X-Microsoft-OutputFormat':'raw-24khz-16bit-mono-pcm'}),ssml.encode())
            require(12000<len(audio)<28800000 and len(audio)%2==0 and any(audio),'Invalid PCM')
            out.writeframes(audio)
            out.writeframes(bytes(12000))


def encode(wav, m4a):
    subprocess.run(['ffmpeg','-v','error','-i',str(wav),'-c:a','aac','-b:a','48k',
                    '-ac','1','-movflags','+faststart',str(m4a)],check=True)
    subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(m4a),'-f','null','-'],check=True)
    return m4a.read_bytes()


def main():
    choice=os.getenv('REQUEST') or 'check'
    book=json.loads((ROOT/'book.js').read_text().strip().removeprefix('const book=').removesuffix(';'))
    for ep in book:
        groups=parts(ep['lines'])
        assert groups and all(list(batches(g)) for g in groups)
    print(len(book),'episodes validated')
    call=authorize()
    key=os.getenv('AZURE_SPEECH_KEY','').strip()
    region=os.getenv('AZURE_SPEECH_REGION','').strip().lower()
    if not key or not region:
        print('Azure Speech configuration pending. No synthesis or upload.')
        require(choice=='check','Azure configuration missing')
        return
    require(re.fullmatch('[a-z0-9]+',region),'Invalid Azure region')
    url='https://'+region+'.tts.speech.microsoft.com/cognitiveservices'
    headers={'Ocp-Apim-Subscription-Key':key,'User-Agent':'EclipseReader'}
    voices=json.loads(request(url+'/voices/list',headers))
    require(any(v.get('ShortName')==VOICE for v in voices),'Voice not available')
    print('Azure Speech and voice verified')
    if choice=='check':
        return
    require(os.getenv('FREE_CONFIRMED')=='true','Confirm free tier before synthesis')
    if choice=='preview':
        groups=[parts(book[0]['lines'])[0][1:5]]
    else:
        require(choice.isdigit() and 1<=int(choice)<=len(book),'Invalid episode')
        groups=parts(book[int(choice)-1]['lines'])
    with tempfile.TemporaryDirectory() as d:
        for index, rows in enumerate(groups,1):
            digest=hashlib.sha256(json.dumps([VOICE,rows]).encode()).hexdigest()[:16]
            name=f'eclipse/de/{choice}-{index:02}-{digest}.m4a'
            existing=call('list_file_names',prefix=name,maxFileCount=1)['files']
            if existing and existing[0]['fileName']==name:
                print('Already available',name)
                continue
            wav=pathlib.Path(d)/f'{index}.wav'
            speak(url,headers,rows,wav)
            payload=encode(wav,wav.with_suffix('.m4a'))
            up=call('get_upload_url')
            meta={'Authorization':up['authorizationToken'],'X-Bz-File-Name':name,
                  'Content-Type':'audio/mp4','X-Bz-Content-Sha1':hashlib.sha1(payload).hexdigest()}
            response=json.loads(request(up['uploadUrl'],meta,payload))
            require(response['fileName']==name and response['contentLength']==len(payload),'Upload mismatch')
            require(response.get('contentSha1')==meta['X-Bz-Content-Sha1'], 'Checksum mismatch')
            with wave.open(str(wav),'rb') as audio:
                print('Verified private upload',name,round(audio.getnframes()/audio.getframerate(),1),'seconds',len(payload),'bytes')


if __name__=='__main__':
    try:
        main()
    except Exception as err:
        sys.exit('Check failed: '+type(err).__name__)

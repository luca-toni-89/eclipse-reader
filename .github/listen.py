import json, pathlib, sys, hashlib, subprocess, tempfile, urllib.request, os, base64
from urllib.parse import quote,urlsplit
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.hazmat.primitives.asymmetric import rsa,padding
from cryptography.fernet import Fernet
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from eclipse_audio import authorize,request,require,BUCKET
call=authorize()
def entry(name):
    matches=call('list_file_names',prefix=name,maxFileCount=1)['files']
    return matches[0] if matches and matches[0]['fileName']==name else None
def upload(name,blob,mime):
    up=call('get_upload_url')
    headers={'Authorization':up['authorizationToken'],'X-Bz-File-Name':name,
       'Content-Type':mime,'X-Bz-Content-Sha1':hashlib.sha1(blob).hexdigest()}
    obj=json.loads(request(up['uploadUrl'],headers,blob))
    require(obj['fileName']==name and obj['contentSha1']==headers['X-Bz-Content-Sha1'],'B2 checksum')
def link(name):
    grant=call('get_download_authorization',fileNamePrefix=name,validDurationInSeconds=604800)
    require(grant['fileNamePrefix']==name,'Invalid prefix')
    return call.download+'/file/'+BUCKET+'/'+name+'?Authorization='+quote(grant['authorizationToken'],safe='')
def get(name):
    obj=entry(name)
    if not obj:return None
    blob=request(link(name),{})
    require(hashlib.sha1(blob).hexdigest()==obj['contentSha1'],'Checksum')
    return blob
pub=pathlib.Path('.github/transfer.pem')
if not pub.exists():
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    data=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
    pub.write_bytes(data)
    upload('eclipse/internal/'+hashlib.sha256(data).hexdigest(),key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),'application/octet-stream')
    print('Prepared import')
    sys.exit()
tracks={}
for i in range(1,16):
    name='eclipse/de/joerg-%02d.m4a'%i
    obj=entry(name)
    job=pathlib.Path('.github/import-%02d.json'%i)
    if not obj and job.exists() and os.getenv('GITHUB_EVENT_NAME')=='push':
        print('Importing',i,flush=True)
        key=serialization.load_pem_private_key(get('eclipse/internal/'+hashlib.sha256(pub.read_bytes()).hexdigest()),password=None)
        wrapped,box=json.loads(job.read_text())
        sec=key.decrypt(base64.b64decode(wrapped),padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
        url=Fernet(sec).decrypt(box.encode()).decode()
        require(url.startswith('https://elevenlabsusercontent.com/database/') and urlsplit(url).path.endswith('/content.mp3'),'Only ElevenLabs audio')
        try:
            with urllib.request.urlopen(url,timeout=120) as resp:
                blob=resp.read(64000000)
        except Exception as err:
            sys.exit('Audio retrieval failed '+str(getattr(err,'code',type(err).__name__)))
        with tempfile.TemporaryDirectory() as tmp:
            target=pathlib.Path(tmp)/'track.m4a'
            subprocess.run(['ffmpeg','-v','error','-xerror','-f','mp3','-i','pipe:0','-map_metadata','-1','-c:a','aac','-b:a','80k','-ac','1','-movflags','+faststart',str(target)],input=blob,check=True)
            duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(target)]))
            print('Duration',duration,flush=True)
            require((230 if i==7 else 410)<duration<1900,'Unexpected duration')
            subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(target),'-f','null','-'],check=True)
            upload(name,target.read_bytes(),'audio/mp4')
        obj=entry(name)
    if obj:
        tracks[i]=link(name)
        print('Available',i,obj['contentLength'])
pathlib.Path('tracks.json').write_text(json.dumps(tracks)+'\n')

"""Publish only a time-limited URL to Luca's approved 53-second excerpt."""
import json, pathlib, sys, hashlib
from urllib.parse import quote, urlsplit
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from eclipse_audio import authorize, require, request, BUCKET
name='eclipse/de/preview-01-13c5047737d8e89f.m4a'
call=authorize()
entry=call('list_file_names',prefix=name,maxFileCount=1)['files'][0]
require(entry['fileName']==name and entry['contentLength']==341944, 'Wrong excerpt')
grant=call('get_download_authorization',fileNamePrefix=name,validDurationInSeconds=604800)
require(grant['fileNamePrefix']==name,'Invalid grant')
base=call.download
require(urlsplit(base).hostname.endswith('.backblazeb2.com'), 'Invalid host')
url=base+'/file/'+BUCKET+'/'+name+'?Authorization='+quote(grant['authorizationToken'],safe='')
audio=request(url,{})
require(len(audio)==341944 and hashlib.sha1(audio).hexdigest()==entry['contentSha1'],'Invalid download')
pathlib.Path('preview.json').write_text(json.dumps({'url':url})+'\n')
print('Verified preview download',len(audio))

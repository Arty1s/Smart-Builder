"""Stand-ins for the platforms' post forms, served in place of the real sites.

They copy the labels and the order of steps the recipes rely on. They prove the
engine and the recipes work together, not that the real sites still look so.
"""
SAVE = """<script>
const posted = d => fetch('/__posted', {method:'POST', body: JSON.stringify(d)});
const $ = s => document.querySelector(s);
const names = i => [...i.files].map(f => f.name);
</script>"""

LINKEDIN = """<div role=dialog><div class=ql-editor contenteditable=true style="min-height:60px"></div>
<button id=add aria-label="Add media">+</button><div id=step></div>
<button class=share-actions__primary-action id=post>Post</button></div><div id=toast></div><script>
let files=[];
$('#add').onclick=()=>{const i=document.createElement('input');i.type='file';i.multiple=true;
 i.onchange=()=>{files=names(i);$('#step').innerHTML='<button id=next>Next</button>';$('#next').onclick=()=>$('#step').innerHTML=''};i.click()};
$('#post').onclick=()=>{posted({text:$('.ql-editor').innerText,files});
 $('#toast').innerHTML='Post successful. <a href="/feed/update/urn:li:share:77">View post</a>'};
</script>"""

FACEBOOK = """<div role=button id=open tabindex=0>What's on your mind?</div><div id=host></div><script>
$('#open').onclick=()=>{$('#host').innerHTML=`<div role=dialog><div role=textbox contenteditable=true style="min-height:60px"></div>
 <div role=button aria-label="Photo/video" id=pv tabindex=0>pv</div><div id=media></div><div role=button aria-label=Post id=post tabindex=0>Post</div></div>`;
 let files=[];
 $('#pv').onclick=()=>{$('#media').innerHTML='<input type=file multiple style="display:none">';
  $('#media input').onchange=e=>{files=names(e.target);$('#media').innerHTML+='<div role=button aria-label="Remove post attachment">x</div>'}};
 $('#post').onclick=()=>{posted({text:$('[role=textbox]').innerText,files});setTimeout(()=>$('#host').innerHTML='',300)}};
</script>"""

INSTAGRAM = """<a href="#" id=create><svg aria-label="New post" width=20 height=20></svg><span>Create</span></a><div id=host></div><script>
let files=[];
const d=h=>$('#host').innerHTML='<div role=dialog>'+h+'</div>';
$('#create').onclick=()=>{d('<button id=sel>Select from computer</button><input type=file multiple style="display:none">');
 $('#sel').onclick=()=>$('input').click();
 $('input').onchange=e=>{files=names(e.target);
  d('<button aria-label="Select crop">c</button><button id=n1>Next</button>');
  $('[aria-label="Select crop"]').onclick=()=>$('[role=dialog]').insertAdjacentHTML('beforeend','<button id=orig>Original</button>');
  $('#n1').onclick=()=>{d('<button id=n2>Next</button>');$('#n2').onclick=()=>{
   d('<div contenteditable=true role=textbox aria-label="Write a caption..." style="min-height:60px"></div><button id=share>Share</button>');
   $('#share').onclick=()=>{posted({text:$('[contenteditable]').innerText,files});d('Your post has been shared.')}}}}};
</script>"""

X = """<div role=dialog><div data-testid=tweetTextarea_0 contenteditable=true style="min-height:60px"></div>
<input data-testid=fileInput type=file multiple style="display:none"><div id=att></div>
<button data-testid=tweetButton aria-disabled=true>Post</button></div><div id=t></div><script>
const b=$('[data-testid=tweetButton]'),i=$('input');
i.onchange=()=>$('#att').innerHTML='<div data-testid=attachments>img</div>';
$('[contenteditable]').oninput=()=>setTimeout(()=>b.setAttribute('aria-disabled','false'),700);
b.onclick=()=>{posted({text:$('[contenteditable]').innerText,files:names(i)});
 if(!location.hash.includes('mute') && !window.MUTE)$('#t').innerHTML='<div data-testid=toast>Your post was sent. <a href="/skept/status/42">View</a></div>'};
</script>"""

TIKTOK = """<input type=file accept="video/*" style="display:none"><div id=host></div><script>
$('input').onchange=()=>{const f=names($('input'));
 $('#host').innerHTML='<div class=public-DraftEditor-content contenteditable=true>'+f[0]+'</div><button data-e2e=post_video_button disabled>Post</button>';
 setTimeout(()=>$('button').disabled=false,600);
 $('button').onclick=()=>{posted({text:$('[contenteditable]').innerText,files:f}).then(()=>location.href='/tiktokstudio/content')}};
</script>"""

PINTEREST = """<input type=file style="display:none"><input id=storyboard-selector-title placeholder="Add a title">
<div contenteditable=true aria-label="Add a detailed description" style="min-height:40px"></div><input id=WebsiteField placeholder="Add a link">
<div data-test-id=storyboard-creation-nav-done><button>Publish</button></div><div id=host></div><script>
$('button').onclick=()=>{posted({text:$('[contenteditable]').innerText,title:$('#storyboard-selector-title').value,link:$('#WebsiteField').value,files:names($('input'))});
 $('#host').innerHTML='<div role=dialog>Your Pin has been published! <a href="/pin/9">See</a></div>'};
</script>"""

PAGES = {"linkedin": LINKEDIN, "facebook": FACEBOOK, "instagram": INSTAGRAM, "x": X, "tiktok": TIKTOK, "pinterest": PINTEREST}

LOGIN = """<h1>Log in</h1><form><input id=u placeholder=Email style="position:absolute;left:100px;top:100px;width:300px;height:40px">
<input id=p type=password placeholder=Password style="position:absolute;left:100px;top:160px;width:300px;height:40px"></form><script>
document.forms[0].onsubmit=e=>{e.preventDefault()};
$('#p').onkeydown=e=>{if(e.key==='Enter'&&$('#u').value==='me@skept.test'&&$('#p').value==='pa ss!1'){
 document.cookie='%s; path=/; domain=.%s; max-age=99999';document.body.innerHTML='<h1>Welcome</h1>'}};
</script>"""


def html(body: str, script: str = "") -> str:
    return f"<!doctype html><meta charset=utf-8><body>{SAVE}<script>{script}</script>{body}</body>"

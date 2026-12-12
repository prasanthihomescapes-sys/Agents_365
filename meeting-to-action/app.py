import sys
from pathlib import Path
import streamlit as st
from agent import SAMPLE, build_graph

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from streamlit_theme import apply_caption_contrast_styles

st.set_page_config(page_title='Meeting-to-Action',page_icon='📋')
apply_caption_contrast_styles()
st.title('Meeting-to-Action')
st.caption('Local-first · Evidence-grounded · Draft only')
demo=st.checkbox('Use built-in demo (no LLM needed)',value=True)
model=st.text_input('Local Ollama model','qwen2.5:3b',disabled=demo)
text=st.text_area('Authorized meeting transcript',SAMPLE if demo else '',height=240,key=f'transcript_{demo}')
st.caption('Only process transcripts you are authorized to use. No email or calendar access. Content is sent only to the local Ollama endpoint in live mode.')
if st.button('Generate drafts',type='primary'):
    try:
        with st.spinner('Extracting and validating…'):
            st.session_state['result']=build_graph().invoke({'transcript':text,'model':model,'demo':demo,'attempts':0,'issues':[]})
    except Exception as e:
        st.session_state.pop('result',None); st.error(str(e))
result=st.session_state.get('result')
if result:
    st.warning('Draft only. Review source evidence and meaning before using. Results reflect the last run.')
    if result['issues']: st.error('Some items were rejected: '+'; '.join(result['issues']))
    a,b,c=st.tabs(['Minutes','Action ledger','Email draft'])
    with a:
        st.markdown(result['minutes'],unsafe_allow_html=False)
        st.download_button('Export minutes',result['minutes'],'minutes.md')
    with b:
        actions=[i for i in result['accepted'] if i['kind']=='action']
        if actions: st.dataframe(actions,use_container_width=True)
        else: st.info('No verified actions extracted.')
    with c:
        st.text_area('Draft — copy manually',result['email'],height=300,key='email_'+str(hash(result['email'])))
        st.download_button('Export email draft',result['email'],'followup.txt')

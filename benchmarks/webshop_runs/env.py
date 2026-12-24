"""WebShop server client extracted from the original runner.

The client talks to the WebShop Docker/Singularity server over HTTP or a
unix socket. It exposes the small surface needed by stateact.WebshopEnv.
"""

import os
import requests
from bs4 import BeautifulSoup
from bs4.element import Comment

WEBSHOP_URL = "http://127.0.0.1:3000"
session = None


def configure(url):
    global WEBSHOP_URL, session
    WEBSHOP_URL = url
    if url.endswith(".sock"):
        import requests_unixsocket
        session = requests_unixsocket.Session()
    else:
        session = requests.Session()


ACTION_TO_TEMPLATE = {
    'Description': 'description_page.html',
    'Features': 'features_page.html',
    'Reviews': 'review_page.html',
    'Attributes': 'attributes_page.html',
}

def clean_str(p):
  return p.encode().decode("unicode-escape").encode("latin1").decode("utf-8")


def tag_visible(element):
    ignore = {'style', 'script', 'head', 'title', 'meta', '[document]'}
    return (
        element.parent.name not in ignore and not isinstance(element, Comment)
    )


# ################################
# # PATCHING THE CONNECTION TO WORK WITH UNIX SOCKETS AS WELL
# # Monkeypatch to switch between unix socket and tcp+port
# import urllib3.connection
# import urllib3.util.connection
# _orig_create_connection = urllib3.util.connection.create_connection

# def patched_create_connection(address, *args, **kwargs):
#     host, port = address
#     if host.startswith("/"):
#         import socket
#         sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
#         sock.connect(host)
#         return sock
#     return _orig_create_connection(address, *args, **kwargs)

# urllib3.util.connection.create_connection = patched_create_connection

# # END OF PATCH
# ################################

if WEBSHOP_URL.endswith(".sock"):
  import requests_unixsocket
  session = requests_unixsocket.Session()

def query_url(base_url,url_path):
  """Handle both unix socket and regular HTTP requests."""
  print(f"Attempting to query URL: {url_path}")
  if base_url.endswith(".sock"): 
    prefix="http+unix://"
    
    socket_root_path = os.path.dirname(os.path.realpath(__file__))
    socket_name=base_url
    full_socket_path = os.path.join(socket_root_path,socket_name)
    full_socket_path_clean = full_socket_path.replace('/', '%2F')

    full_url = prefix+full_socket_path_clean+url_path
    print(full_url)

    # Access /path/to/page from /tmp/profilesvc.sock
    response = session.get(full_url)
  
    
  else:
    full_url = base_url + url_path
    response = requests.get(full_url)
  return response.text

# def transform_options(options):
#   """if options dict then turn into url param"""
#       if type(options)==dict:
#         param = ''
#         for k in sorted(options):
#           param += f'"{k}":"{options[k]}"'
#           if k != sorted(options)[-1]:
#             param += ','
#         return '{' + param + '}'
#       else:
#         return options
  

def webshop_text(session, page_type, query_string='', page_num=1, asin='', options={}, subpage='', **kwargs):
    if page_type == 'init':
      url_path = (
          f'/{session}'
      )
    if page_type == 'search':
      url_path = (
          f'/search_results/{session}/'
          f'{query_string}/{page_num}'
      )
    elif page_type == 'item':
      url_path = (
          f'/item_page/{session}/'
          f'{asin}/{query_string}/{page_num}/{options}'
      )
    elif page_type == 'item_sub':
      url_path = (
          f'/item_sub_page/{session}/'
          f'{asin}/{query_string}/{page_num}/{subpage}/{options}'
      )
    elif page_type == 'end':
      url_path = (
          f'/done/{session}/'
          f'{asin}/{options}'
      )
    # print(url)
    html = query_url(WEBSHOP_URL, url_path)
    html_obj = BeautifulSoup(html, 'html.parser')
    texts = html_obj.findAll(text=True)
    visible_texts = list(filter(tag_visible, texts))
    # visible_texts = [str(text).strip().strip('\\n') for text in visible_texts]
    # if page_type == 'end': import pdb; pdb.set_trace()
    # Otherwise, return an observation with tags mapped to specific, unique separators
    observation = ''
    option_type = ''
    options = {}
    asins = []
    cnt = 0
    prod_cnt = 0
    just_prod = 0
    for t in visible_texts:
        if t == '\n': continue
        if t.replace('\n', '').replace('\\n', '').replace(' ', '') == '': continue
        # if t.startswith('Instruction:') and page_type != 'init': continue
        # print(t.parent.name, t)
        if t.parent.name == 'button':  # button
            processed_t = f'\n[{t}] '
        elif t.parent.name == 'label':  # options
            if f"'{t}'" in url_path:
                processed_t = f'[[{t}]]'
                # observation = f'You have clicked {t}.\n' + observation
            else:
                processed_t = f'[{t}]'
            options[str(t)] = option_type
            # options[option_type] = options.get(option_type, []) + [str(t)]
        elif t.parent.get('class') == ["product-link"]: # product asins
            processed_t = f'\n[{t}] '
            if prod_cnt >= 3:
              processed_t = ''
            prod_cnt += 1
            asins.append(str(t))
            just_prod = 0
        else: # regular, unclickable text
            processed_t =  '\n' + str(t) + ' '
            if cnt < 2 and page_type != 'init': processed_t = ''
            if just_prod <= 2 and prod_cnt >= 4: processed_t = ''
            option_type = str(t)
            cnt += 1
        just_prod += 1
        observation += processed_t
    info = {}
    if options:
      info['option_types'] = options
    if asins:
      info['asins'] = asins
    if 'Your score (min 0.0, max 1.0)' in visible_texts:
      idx = visible_texts.index('Your score (min 0.0, max 1.0)')
      info['reward'] = float(visible_texts[idx + 1])
      observation = 'Your score (min 0.0, max 1.0): ' + (visible_texts[idx + 1])
    return clean_str(observation), info

class webshopEnv:
  def __init__(self):
    self.sessions = {}
  
  def step(self, session, action):
    done = False
    observation_ = None
    if action == 'reset':
      self.sessions[session] = {'session': session, 'page_type': 'init'}
    elif action.startswith('think['):
      observation = 'OK.'
    elif action.startswith('search['):
      assert self.sessions[session]['page_type'] == 'init'
      query = action[7:-1]
      self.sessions[session] = {'session': session, 'page_type': 'search',
                                'query_string': query, 'page_num': 1}
    elif action.startswith('click['):
      button = action[6:-1]
      if button == 'Buy Now':
        assert self.sessions[session]['page_type'] == 'item'
        self.sessions[session]['page_type'] = 'end'
        done = True
      elif button == 'Back to Search':
        assert self.sessions[session]['page_type'] in ['search', 'item_sub', 'item']
        self.sessions[session] = {'session': session, 'page_type': 'init'}
      elif button == 'Next >':
        # assert False # ad hoc page limitation
        assert self.sessions[session]['page_type'] == 'search'
        self.sessions[session]['page_num'] += 1
      elif button == '< Prev':
        assert self.sessions[session]['page_type'] in ['search', 'item_sub', 'item']
        if self.sessions[session]['page_type'] == 'search':
          # assert False # ad hoc page limitation
          self.sessions[session]['page_num'] -= 1
        elif self.sessions[session]['page_type'] == 'item_sub':
          self.sessions[session]['page_type'] = 'item'
        elif self.sessions[session]['page_type'] == 'item':
          self.sessions[session]['page_type'] = 'search'
          self.sessions[session]['options'] = {}
      elif button in ACTION_TO_TEMPLATE:
        assert self.sessions[session]['page_type'] == 'item'
        self.sessions[session]['page_type'] = 'item_sub'
        self.sessions[session]['subpage'] = button
      else:
        if self.sessions[session]['page_type'] == 'search':
          assert button in self.sessions[session].get('asins', [])  # must be asins
          self.sessions[session]['page_type'] = 'item'
          self.sessions[session]['asin'] = button
        elif self.sessions[session]['page_type'] == 'item':
          assert 'option_types' in self.sessions[session]
          assert button in self.sessions[session]['option_types'], (button, self.sessions[session]['option_types'])  # must be options
          option_type = self.sessions[session]['option_types'][button]
          if not 'options' in self.sessions[session]:
            self.sessions[session]['options'] = {}
          self.sessions[session]['options'][option_type] = button
          observation_ = f'You have clicked {button}.'
    else:
      assert False
    observation, info = webshop_text(**self.sessions[session])
    if observation_:
      observation = observation_
    self.sessions[session].update(info)
    reward = info.get('reward', 0.0)
    return observation, reward, done


class WebshopClient:
    """Client adapter for ``stateact.envs.WebshopEnv``."""

    def __init__(self, url, session_prefix="fixed"):
        configure(url)
        self.env = webshopEnv()
        self.session_prefix = session_prefix
        self.episode = 0
        self.current_session = None

    def reset(self, same_task=False):
        """Start an episode, reusing the current session for a retry.

        The server keys the goal by session id and caches it in
        ``user_sessions``, so asking for the *same* session again returns the
        same instruction. That gives Reflexion a same-goal retry; a plain
        reset advances to a new session (and therefore a new random goal).
        """
        if same_task and self.current_session is not None:
            name = self.current_session
        else:
            name = f"{self.session_prefix}_{self.episode}"
            self.episode += 1
            self.current_session = name
        observation, reward, done = self.env.step(name, "reset")
        return observation, {"reward": reward, "done": done}

    def step(self, action):
        try:
            observation, reward, done = self.env.step(
                self.episode_name(), action
            )
        except AssertionError:
            # The original runner turned an unusable action into an
            # observation and kept playing.
            observation, reward, done = "Invalid action!", 0.0, False
        return observation, reward, done, {"reward": reward, "done": done}

    def episode_name(self):
        return f"{self.session_prefix}_{self.episode - 1}"

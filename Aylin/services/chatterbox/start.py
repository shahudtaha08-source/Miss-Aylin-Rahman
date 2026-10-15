import os
import uvicorn

host = os.getenv('CHATTERBOX_HOST', '0.0.0.0')
port = int(os.getenv('CHATTERBOX_PORT', '8000'))
uvicorn.run('app:app', host=host, port=port, reload=False)

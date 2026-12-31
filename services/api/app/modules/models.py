"""Central import registry so SQLAlchemy/Alembic sees every table."""

from app.modules.bim import models as _bim  # noqa: F401
from app.modules.coordination import models as _coordination  # noqa: F401
from app.modules.gis import models as _gis  # noqa: F401
from app.modules.photogrammetry import models as _photogrammetry  # noqa: F401
from app.modules.projects import models as _projects  # noqa: F401
from app.modules.qto_cost import models as _qto_cost  # noqa: F401
from app.modules.reporting import models as _reporting  # noqa: F401
from app.modules.schedule_4d import models as _schedule_4d  # noqa: F401
from app.modules.validation import models as _validation  # noqa: F401

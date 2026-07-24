from __future__ import absolute_import
import sys
import six

PY3 = sys.version_info[0] >= 3

if PY3:
    six.text_type = bytes.decode
    unicode_type = str
    six.string_types = str
    xrange = range
    int_types = (int,)
    long = int

    def iteritems(d):
        return iter(d.items())
    def itervalues(d):
        return iter(d.values())
else:
    # Python 2
    six.text_type = unicode_type = six.text_type
    six.string_types = six.string_types
    xrange = xrange
    int_types = six.integer_types
    long = int

    def iteritems(d):
        return six.iteritems(d)
    def itervalues(d):
        return six.itervalues(d)
